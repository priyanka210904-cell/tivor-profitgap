"""Industry comparison lines (change request B3, H-11; add-on C-00.4, C-10).

    compare_job(conn, job_id)       # every usable pairing -> one ext_comparison row; run after the quarterly comparison
    stored_lines(conn, job_id)      # the lines as the views print them (decrypted), tag E, with source and "as of"

Only like for like (B3, H-11): the client's figure is the same-quarter-last-year change of the paired metric, already
checked on both engines (rediag_diffs, view year_on_year); the outside figure is the change of the paired series over
exactly the same months, the same frequency and the same adjustment (client figures are never seasonally adjusted, so
only a not-adjusted series compares). A quarter of a monthly series is the registry's aggregate of all three months;
a month the publisher did not publish means no comparison, never an estimate. The outside % change is worked out on
both engines. One fixed sentence per figure, code's words only; context, never a target or a score.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_EVEN, Decimal, localcontext

from pg.ext import TAG
from pg.ext import registry as REG

PCT_SCALE = 10
Q = Decimal(1).scaleb(-PCT_SCALE)


@dataclass(frozen=True)
class Line:
    pairing_id: str
    metric: str
    period_before: str
    period_after: str
    comparable: bool
    text: str
    months: tuple[str, ...] = ()
    source_id: str | None = None
    fetch_id: int | None = None
    vintage: str = ""
    client_pct: str | None = None
    outside_pct: str | None = None
    reason: str | None = None


def months_of(period: str, *, country: str, fy_start_month: int) -> list[str]:
    from pg.analysis.input_gate.contract import parse_period
    p = parse_period(period, country=country, fy_start_month=fy_start_month)
    if p is None or p.kind not in ("quarter", "month"):
        return []
    out, y, m = [], p.start.year, p.start.month
    while (y, m) <= (p.end.year, p.end.month):
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def aggregate(values: list[Decimal], how: str) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = 60
        total = sum(values, Decimal(0))
        # a mean is rounded half-even at 10^-10 before the % change, exactly as engine 2 does
        return total if how == "sum" else (total / len(values)).quantize(Q, rounding=ROUND_HALF_EVEN)


def pct(before: Decimal, after: Decimal) -> Decimal:
    with localcontext() as ctx:
        ctx.prec = 60
        return ((after - before) / before).quantize(Q, rounding=ROUND_HALF_EVEN)


def pct_sql(months_before: list[Decimal], months_after: list[Decimal], how: str) -> Decimal:
    """Engine 2: the same % change in DuckDB on exact integers (10^-10 units), half-even like step 8's pg_rhe."""
    import duckdb

    from pg.rediagnosis.compare_sql import _MACRO, _units

    con = duckdb.connect(":memory:")
    try:
        con.execute(_MACRO)
        con.execute("CREATE TABLE v (side VARCHAR, u HUGEINT)")
        con.executemany("INSERT INTO v VALUES (?, ?)", [("b", str(_units(f"{x:f}"))) for x in months_before]
                        + [("a", str(_units(f"{x:f}"))) for x in months_after])
        agg = "sum(u)" if how == "sum" else "pg_rhe(sum(u), count(*))"
        # the mean is rounded at 10^-10 first; the % is the change of the two aggregates
        b, a = con.execute(f"SELECT (SELECT {agg} FROM v WHERE side = 'b'), (SELECT {agg} FROM v WHERE side = 'a')"
                           ).fetchone()
        r = con.execute(f"SELECT pg_rhe((CAST(? AS HUGEINT) - CAST(? AS HUGEINT)) * CAST({10 ** PCT_SCALE} AS HUGEINT),"
                        f" CAST(? AS HUGEINT))", [str(a), str(b), str(b)]).fetchone()[0]
        return Decimal(int(r)).scaleb(-PCT_SCALE)
    finally:
        con.close()


def _word(x: Decimal, words: dict) -> str:
    return words.get("up", "rose") if x > 0 else words.get("down", "fell") if x < 0 else words.get("flat", "did not change")


def _fmt_pct(x: Decimal) -> str:
    from pg.core.format import fmt
    return fmt(abs(x), "pct", precision=1)


def _vintage_end(vintage: str) -> date | None:
    """The last day of the month a vintage names ("data through 2026-09" -> 2026-09-30); None when it names none."""
    v = vintage.removeprefix("data through ").strip()
    try:
        y, m = int(v[:4]), int(v[5:7])
    except ValueError:
        return None
    return date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1)


def build_line(reg: REG.Registry, pairing: dict, source: dict, client_row: dict | None, obs: dict[str, Decimal | None],
               fetch: tuple[int, str] | None, *, country: str, fy_start_month: int, metric_name: str,
               one_route: bool = True, today: date | None = None) -> Line:
    """Pure: one line for one pairing. `client_row`: the rediag_diffs year_on_year row of the paired metric;
    `obs`: month or quarter -> value (None = flagged by the publisher) from one fetch. `one_route`: the fetch has no
    second route (page twin) behind it, so the line says "one source" (N14). `today`: data whose newest month ended
    more than `reg.stale_days` before it says "older data" (add-on C-10 §8)."""
    pid, metric = pairing["pairing_id"], pairing["client_metric"]

    def refuse(reason: str, before: str = "", after: str = "") -> Line:
        return Line(pid, metric, before, after, False, reg.lines["not_comparable"].format(metric=metric_name,
                                                                                        reason=reason), reason=reason)

    if client_row is None or not client_row.get("comparable") or client_row.get("pct_change") is None:
        return refuse("no like-for-like change of this figure on the same quarter last year")
    b_per, a_per = client_row["period_before"], client_row["period_after"]
    if source["seasonal_adjustment"] != "nsa":
        return refuse("the outside series is seasonally adjusted and your figures are not", b_per, a_per)
    if fetch is None:
        return refuse(reg.lines["outage"].rstrip("."), b_per, a_per)
    mb, ma = (months_of(p, country=country, fy_start_month=fy_start_month) for p in (b_per, a_per))
    if source["frequency"] == "quarterly":
        keys_b = [f"{mb[0][:4]}-Q{(int(mb[0][5:]) - 1) // 3 + 1}"] if mb else []
        keys_a = [f"{ma[0][:4]}-Q{(int(ma[0][5:]) - 1) // 3 + 1}"] if ma else []
        if mb and (int(mb[0][5:]) - 1) % 3:
            return refuse("the outside quarters are calendar quarters and yours are not", b_per, a_per)
    elif source["frequency"] == "monthly":
        keys_b, keys_a = mb, ma
    else:
        return refuse(f"the outside series is {source['frequency']}", b_per, a_per)
    if not keys_b or not keys_a:
        return refuse("the periods are not quarters or months", b_per, a_per)
    missing = [k for k in keys_b + keys_a if obs.get(k) is None]
    if missing:
        return refuse(reg.lines["not_published"].format(publisher=source["publisher"], months=", ".join(missing))
                      .rstrip("."), b_per, a_per)
    how = pairing.get("aggregate") or "none"
    if how == "none" and len(keys_a) > 1:
        return refuse("the registry gives no way to make a quarter from the months", b_per, a_per)
    vb, va = [obs[k] for k in keys_b], [obs[k] for k in keys_a]
    outside = pct(aggregate(vb, how), aggregate(va, how)) if how != "none" else pct(vb[0], va[0])
    twin = pct_sql(vb, va, how if how != "none" else "sum")
    if twin != outside:
        raise ValueError(f"{pid}: the two engines disagree on the outside change ({outside} vs {twin})")
    client = Decimal(client_row["pct_change"])
    notice = source.get("endorsement_notice")
    tail = reg.lines.get("one_source", "") if one_route else ""
    end = _vintage_end(fetch[1])
    if today is not None and end is not None and (today - end).days > reg.stale_days:
        tail += reg.lines.get("older_data", "").format(publisher=source["publisher"],
                                                       vintage=fetch[1].removeprefix("data through "))
    text = reg.lines["compared"].format(
        metric=metric_name, client_word=_word(client, reg.words), client_pct=_fmt_pct(client),
        scope=pairing.get("scope") or "your industry", outside_word=_word(outside, reg.words),
        outside_pct=_fmt_pct(outside), publisher=source["publisher"], series_title=source["series_title"],
        vintage=fetch[1].removeprefix("data through "), notice=f" {notice}" if notice else "") + tail
    return Line(pid, metric, b_per, a_per, True, text, tuple(keys_b + keys_a), source["source_id"], fetch[0],
                fetch[1], f"{client:f}", f"{outside:f}")


def compare_job(conn, job_id: str, reg: REG.Registry | None = None) -> list[Line]:
    from pg.crypto.envelope import encrypt_value
    from pg.crypto.keys import client_dek
    from pg.rediagnosis.run import _registry

    reg = reg or REG.load()
    client_id, country, fy, industry = conn.execute(
        """SELECT c.id::text, c.country::text, c.fy_start_month, c.industry_group FROM jobs j
             JOIN clients c ON c.id = j.client_id WHERE j.id = %s""", (job_id,)).fetchone()
    naics = [r[0] for r in conn.execute("SELECT naics_code FROM ext_naics_map WHERE client_id = %s", (client_id,))]
    pairings = [p for p in reg.usable_pairings() if REG.applies(p, industry, naics)]   # its own industry, code confirmed
    refs = _reference_lines(conn, job_id, reg)
    if not pairings and not refs:
        return []
    names = _registry()[1]
    dek, _ = client_dek(conn, client_id)
    for r in refs:                                  # public figures from a downloaded file, this client only
        rid = conn.execute("SELECT gen_random_uuid()::text").fetchone()[0]
        conn.execute("DELETE FROM ext_comparison WHERE job_id = %s AND pairing_id = %s", (job_id, r["pairing_id"]))
        conn.execute(
            """INSERT INTO ext_comparison (id, client_id, job_id, pairing_id, client_metric, client_period_before,
                   client_period_after, reference_id, vintage, months, engines_equal, line_template,
                   rendered_line_enc, comparable, not_comparable_reason)
               VALUES (%s,%s,%s,%s,%s,'-',%s,%s,%s,%s,true,%s,%s,%s,%s)""",
            (rid, client_id, job_id, r["pairing_id"], r["client_metric"], r["period_after"], r["reference_id"],
             r["vintage"], list(r["months"]), r["template"],
             encrypt_value(dek, r["text"].encode("utf-8"), table="ext_comparison", column="rendered_line_enc",
                           row_id=rid), r["comparable"], r["reason"]))
    out = []
    for p in pairings:
        src = conn.execute("SELECT * FROM ext_source WHERE source_id = %s AND status = 'approved'",
                           (p["source_id"],))
        cols = [d.name for d in src.description]
        row = src.fetchone()
        if row is None:
            continue
        source = dict(zip(cols, row))
        r = conn.execute(
            """SELECT comparable, period_before, period_after, pct_change::text FROM rediag_diffs
                WHERE job_id = %s AND metric_id = %s AND view = 'year_on_year' LIMIT 1""",
            (job_id, p["client_metric"])).fetchone()
        client_row = dict(zip(("comparable", "period_before", "period_after", "pct_change"), r)) if r else None
        f = conn.execute("""SELECT fetch_id, vintage, twin_fetch_id IS NULL FROM ext_fetch WHERE source_id = %s
                             AND route <> 'page_twin' ORDER BY fetch_id DESC LIMIT 1""", (p["source_id"],)).fetchone()
        obs = {k: v for k, v in conn.execute("SELECT period, value_dec FROM ext_obs WHERE fetch_id = %s",
                                             (f[0],)).fetchall()} if f else {}
        name = (names.get(p["client_metric"]) or {}).get("display_name") or p["client_metric"].replace("_", " ")
        line = build_line(reg, p, source, client_row, obs, (int(f[0]), f[1]) if f else None, country=country,
                          fy_start_month=int(fy), metric_name=name.lower(), one_route=bool(f[2]) if f else True,
                          today=date.today())
        rid = conn.execute("SELECT gen_random_uuid()::text").fetchone()[0]
        conn.execute("DELETE FROM ext_comparison WHERE job_id = %s AND pairing_id = %s", (job_id, p["pairing_id"]))
        conn.execute(
            """INSERT INTO ext_comparison (id, client_id, job_id, pairing_id, client_metric, client_period_before,
                   client_period_after, source_id, fetch_id, vintage, months, client_pct, outside_pct, engines_equal,
                   line_template, rendered_line_enc, comparable, not_comparable_reason)
               VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,true,%s,%s,%s,%s)""",
            (rid, client_id, job_id, p["pairing_id"], p["client_metric"], line.period_before or "-",
             line.period_after or "-", p["source_id"], line.fetch_id, line.vintage or "none", list(line.months),
             line.client_pct, line.outside_pct, "compared" if line.comparable else "not_comparable",
             encrypt_value(dek, line.text.encode("utf-8"), table="ext_comparison", column="rendered_line_enc",
                           row_id=rid), line.comparable, line.reason))
        out.append(line)
    return out


def _reference_lines(conn, job_id: str, reg: REG.Registry) -> list[dict]:
    from pg.ext.references import reference_lines
    return reference_lines(conn, job_id, reg)


def stored_lines(conn, job_id: str) -> list[dict]:
    from pg.crypto.envelope import open_text
    from pg.crypto.keys import client_dek

    rows = conn.execute(
        """SELECT x.id::text, x.client_id::text, x.rendered_line_enc, x.comparable, x.vintage, x.revised_at_signoff,
                  COALESCE(s.publisher, r.publisher), s.endorsement_notice
             FROM ext_comparison x LEFT JOIN ext_source s ON s.source_id = x.source_id
                  LEFT JOIN ext_client_reference r ON r.id = x.reference_id
            WHERE x.job_id = %s ORDER BY x.pairing_id""", (job_id,)).fetchall()
    if not rows:
        return []
    dek, _ = client_dek(conn, rows[0][1], create=False)
    return [{"line": open_text(dek, r[2], table="ext_comparison", column="rendered_line_enc", row_id=r[0]),
             "comparable": r[3], "as_of": r[4], "revised_since_fetch": r[5], "source": r[6], "notice": r[7],
             "tag": TAG} for r in rows]


RECHECK_EVERY_HOURS = 6         # a job waiting for its reviewer is asked again at most this often (and once at least)


def recheck_for_review(conn=None, *, opener=None) -> dict:
    """The engine's pass for H-11 (04 §19 "At sign-off"): every job waiting for its reviewer (status in_review) whose
    comparison lines use a fetch is re-checked before approval, so the look list (group 17) shows a revision while the
    reviewer can still see it. An outage leaves the lines as they are, with their "as of" date, and is tried again
    after RECHECK_EVERY_HOURS; stored bytes that no longer match their checksum are logged and stop that job's
    re-check (the report is then held after approval, never silent). One job never stops the others."""
    from pg.core.log import get_logger
    from pg.db.connect import connect
    from pg.ext.actions import _same
    from pg.ext.adapters.bls import AdapterRefused

    log = get_logger(__name__)
    done = {"jobs": 0, "revised": 0, "failed": 0}
    with (connect() if conn is None else _same(conn)) as c:
        jobs = [r[0] for r in c.execute(
            """SELECT DISTINCT x.job_id::text FROM ext_comparison x JOIN jobs j ON j.id = x.job_id
                WHERE j.status = 'in_review' AND x.fetch_id IS NOT NULL
                  AND (x.rechecked_at IS NULL OR x.rechecked_at < now() - make_interval(hours => %s))
                ORDER BY 1""", (RECHECK_EVERY_HOURS,)).fetchall()]
        for job_id in jobs:
            try:
                with c.transaction():
                    revised = recheck_at_signoff(c, job_id, opener=opener)
                done["revised"] += len(revised)
            except (OSError, AdapterRefused, ValueError) as e:
                done["failed"] += 1
                log.warning("outside data of job %s could not be re-checked before sign-off: %s", job_id,
                            type(e).__name__)
            c.execute("UPDATE ext_comparison SET rechecked_at = now() WHERE job_id = %s AND fetch_id IS NOT NULL",
                      (job_id,))
            done["jobs"] += 1
    return done


def verify_lines(conn, job_id: str) -> list[int]:
    """After approval: the fetches the approved lines used still match their checksums. Returns the ones that do not
    (the report is then held). No source is asked again here: approved content does not change after sign-off."""
    from pg.ext import store
    return [int(fid) for (fid,) in conn.execute(
        "SELECT DISTINCT fetch_id FROM ext_comparison WHERE job_id = %s AND fetch_id IS NOT NULL", (job_id,)).fetchall()
        if not store.verify_fetch(conn, int(fid))]


def recheck_at_signoff(conn, job_id: str, *, opener=None) -> list[str]:
    """H-11: every fetch a stored line used is re-checked (checksum, then the source again). A revised source makes a
    new fetch; the line is rebuilt on it and marked revised. Returns the pairing ids that were revised."""
    from pg.ext import store

    revised = []
    for pid, fid in conn.execute("SELECT pairing_id, fetch_id FROM ext_comparison WHERE job_id = %s "
                                 "AND fetch_id IS NOT NULL", (job_id,)).fetchall():
        if store.recheck(conn, int(fid), opener=opener) is not None:
            revised.append(pid)
    if revised:
        compare_job(conn, job_id)
        conn.execute("UPDATE ext_comparison SET revised_at_signoff = true WHERE job_id = %s AND pairing_id = ANY(%s)",
                     (job_id, revised))
    return revised


def to_json(lines: list[Line]) -> str:
    return json.dumps([line.__dict__ for line in lines], default=str)


def ranges_for_job(conn, job_id: str, reg: REG.Registry | None = None) -> dict[str, dict]:
    """Industry ranges for the radar (rr_industry_benchmark; add-on C-10 §4), read from the store: for each usable
    registry range of the client's own industry (confirmed NAICS code), the newest year both the low and the high
    series have a published value (flags are never used), scaled to the client's terms. Keyed by client metric.
    The radar compares the client's full calendar year with that same year only."""
    reg = reg or REG.load()
    client_id, industry = conn.execute(
        "SELECT c.id::text, c.industry_group FROM jobs j JOIN clients c ON c.id = j.client_id WHERE j.id = %s",
        (job_id,)).fetchone()
    naics = [r[0] for r in conn.execute("SELECT naics_code FROM ext_naics_map WHERE client_id = %s", (client_id,))]
    out: dict[str, dict] = {}
    for r in reg.usable_ranges():
        if not REG.applies(r, industry, naics):
            continue
        sides = {}
        for side in ("low", "high"):
            sid = r[f"{side}_source"]
            row = conn.execute(
                """SELECT s.status, f.fetch_id, f.vintage FROM ext_source s
                     JOIN LATERAL (SELECT fetch_id, vintage FROM ext_fetch WHERE source_id = s.source_id
                                    AND route <> 'page_twin' ORDER BY fetch_id DESC LIMIT 1) f ON true
                    WHERE s.source_id = %s""", (sid,)).fetchone()
            if row is None or row[0] != "approved":
                break
            obs = {p: (v, printed) for p, v, printed in conn.execute(
                """SELECT period, value_dec, value_printed FROM ext_obs WHERE fetch_id = %s AND flag IS NULL
                     AND period ~ '^[0-9]{4}$'""", (row[1],)).fetchall()}
            sides[side] = (sid, obs, row[2])
        if len(sides) != 2:
            continue
        common = sorted(set(sides["low"][1]) & set(sides["high"][1]))
        if not common:
            continue
        year = common[-1]
        scale = Decimal(str(r.get("scale_to_client", "1")))
        low, high = sides["low"][1][year][0] * scale, sides["high"][1][year][0] * scale
        if low > high:
            continue                                   # a range that is not one is never used
        src = reg.sources[r["low_source"]]
        out[r["client_metric"]] = {
            "range_id": r["range_id"], "year": year, "low": low, "high": high,
            "low_printed": sides["low"][1][year][1], "high_printed": sides["high"][1][year][1],
            "publisher": src["publisher"], "series": (reg.sources[r["low_source"]]["series_title"],
                                                     reg.sources[r["high_source"]]["series_title"]),
            "vintage": sides["low"][2], "notice": src.get("endorsement_notice"), "tag": TAG}
    return out
