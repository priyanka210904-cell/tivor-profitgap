"""Step 8 cross-metric tests (04-PIPELINE.md §10.5; R-037). Run once, on the output both engines agreed on.

Type `block` stops the gate; type `question` raises a question for the person (step 9) and never blocks.
Implemented here: X-01 … X-13, X-16 (step 8's part), X-17, X-18, X-19 (a planted test; owner 2026-10-24), X-21 (draft, od-1203-6), TB-BANK, BS-BANK and BANK-TWIN. X-13 compares each
packing-credit ledger's debits with the bank's payments to it (owner decision 2026-10-22: "ledger debits"). X-11 compares
the register's revenue with a dated trial balance (owner decision A3 (c), 2026-10-16: any difference is shown with its
amount; above `x11_tolerance` of the trial balance's revenue it blocks and becomes a question); TB-BANK ties the trial
balance's bank accounts to the bank statement's balance on the same date, exactly. X-05 runs per ledger and X-12
compares the related party's ledger with the bank (owner decisions 2026-10-17); a ledger year no file covers (A),
related-party bank money in a year the ledger does not cover (B), a bank book and statement that disagree (D,
BANK-TWIN) and a year with no bank records (E) block and raise decision A3's question (owner decisions 2026-10-20, K1).
Where a file a check compares against is present but its comparison is not built yet (P&L, tax returns), a blocking
check fails and a question check asks, never a silent pass. Not yet: X-14/X-15 (render time,
steps 12-13), X-16's storyline check (steps 12-13), X-20, X-21 (need metrics or tables still listed under
metrics_needed). These ids are 04 §10.5's; 06 §8 uses X-10 … X-13 for other tests.
"""

from __future__ import annotations

from datetime import date
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Any, Callable

from pg.compute import sources_uses
from pg.core.decimal_ctx import D, fixed

ZERO = Decimal(0)
REVENUE_SOURCES = ("financial_statements", "profit_and_loss", "trial_balance")   # X-11: revenue to compare with
LEDGERS = ("account_ledger", "general_ledger")                                     # X-12, X-13: ledgers (04 §6.3)
VIA_PC = "via_pc_account"   # X-13: `routing` fact value for money routed through the packing-credit account (04 §8)


def _v(metrics: dict, mid: str, period: str) -> Decimal | None:
    m = metrics.get((mid, period))
    return None if m is None or m["value"] is None else D(m["value"])


def x03_row(metrics: dict, month_rows: list[dict], period: str) -> tuple[str, dict[str, Any]]:
    """X-03 (sales by month add up to the year) for one period: (result, detail). With no sales figure on either side
    (no register locked, or the year's sales not measurable, e.g. no printed rate) there is nothing to compare: the row
    is not_measurable with the reason, never a "fail" (N5; C7 #28). Any figure on either side is compared exactly."""
    rev = _v(metrics, "revenue_invoiced", period)
    by_month = sum((D(r["revenue_invoiced"]) for r in month_rows if r["revenue_invoiced"]), ZERO)
    if rev is None and not any(r["revenue_invoiced"] for r in month_rows):
        why = (metrics.get(("revenue_invoiced", period)) or {}).get("reason")
        detail: dict[str, Any] = {"reason": "no sales register is locked for this period" if why in (None, "source_missing")
                                  else "sales invoiced is not measurable for this period"}
        if why not in (None, "source_missing"):
            detail["metric_reason"] = why
        return "not_measurable", dict(detail, sum_by_month=by_month, revenue_invoiced=rev)
    return ("pass" if rev is not None and by_month == rev else "fail"), {"sum_by_month": by_month, "revenue_invoiced": rev}


X16_PARTS = ("customer_collections", "related_party_in")


def x16_finding(period: str, measured: set[str]) -> str:
    """X-16's fixed finding (owner's answer 2026-10-23: state the tie only). Figures are placeholders filled by code;
    a part whose figure is not measurable is left out of the sentence."""
    parts = []
    if "customer_collections" in measured:
        parts.append(f"customers paid {{{{m:customer_collections@{period}}}}}")
    if "related_party_in" in measured:
        parts.append(f"the related party put in {{{{m:related_party_in@{period}}}}}")
    parts.append(f"the bank balance went from {{{{m:opening_cash@{period}}}}} to {{{{m:closing_cash@{period}}}}}")
    said = ", ".join(parts[:-1]) + (", and " if len(parts) > 1 else "") + parts[-1]
    return (f"Loan repayments of {{{{m:financing_out@{period}}}}} were more than new borrowing of "
            f"{{{{m:financing_in@{period}}}}}. In the same period {said}. Where all the cash came from and went: "
            f"{{{{t:sources_uses@{period}}}}}.")


def x11_compare(register: Decimal, books: Decimal, tolerance: Decimal) -> dict[str, Any]:
    """Owner decision A3 (c) with (ii), 2026-10-16: register revenue against the trial balance's revenue. Any
    difference is kept with its amount; it passes only when |difference| <= tolerance x |books| (exact, no division);
    above that it blocks and becomes a question. Books of 0 against a register that is not 0 cannot be within."""
    diff = register - books
    within = abs(diff) <= tolerance * abs(books)
    share = None if books == 0 else fixed(abs(diff) / abs(books), 10)
    return {"result": "pass" if within else "fail", "difference": diff, "difference_share": share,
            "within_tolerance": "yes" if within else "no"}


X11_QUESTION = {
    "kind": "gap", "origin": "xtest", "check": "X-11", "blocks_gate": True,
    "text_tpl": "The sales register and the trial balance disagree on revenue by more than the allowed difference. "
                "What should happen?",
    "options": [
        {"id": "A", "label": "Keep the job held while the records are checked", "effect_ref": None,
         "effect_none_reason": "no_figure_yet"},
        {"id": "B", "label": "Send it back: a file needs fixing against its source", "effect_ref": None,
         "effect_none_reason": "no_figure_yet"},
        {"id": "C", "label": "Mark revenue \"Couldn't verify\" (a named person decides; listed for sign-off)",
         "effect_ref": None, "effect_none_reason": "no_figure_yet"}],
    "conservative_option": "A", "recommendation": None,
    "no_recommendation_text": "We don't have a recommendation for this one.", "answer": None}


def gap_question(check: str, subject: str, text: str, last: str | None = None) -> dict:
    """Owner decision K1 (2026-10-20): a step-8 block below becomes a question with decision A3's options (hold, send
    back, a named person's choice), as X-11's does. Nothing happens until a person answers (step 9 answers it)."""
    return {"kind": "gap", "origin": "xtest", "check": check, "blocks_gate": True, "subject": subject,
            "text_tpl": text,
            "options": [
                {"id": "A", "label": "Keep the job held while the records are checked", "effect_ref": None,
                 "effect_none_reason": "no_figure_yet"},
                {"id": "B", "label": "Send it back: a file is missing or needs fixing against its source",
                 "effect_ref": None, "effect_none_reason": "no_figure_yet"},
                {"id": "C", "label": last or "Mark these figures \"Couldn't verify\" (a named person decides; "
                                             "listed for sign-off)",
                 "effect_ref": None, "effect_none_reason": "no_figure_yet"}],
            "conservative_option": "A", "recommendation": None,
            "no_recommendation_text": "We don't have a recommendation for this one.", "answer": None}


def bank_twin_rows(bank_files: list[dict], bank_sources: list[dict], fiscal_years: list[str]) -> list[dict]:
    """BANK-TWIN (owner decision D, 2026-10-20; the check id is a developer default). When a person chose which of a
    bank book and a bank statement of the same account feeds the figures, the other must agree with it per fiscal year,
    exactly (no tolerance): money in, money out and closing balance, from both engines' `bank_files` (CONTRACT v7 §7).
    A difference, or a balance missing in either file, fails (block) with each amount, and raises decision A3's question
    (K1). A year only one of the two files covers is `not_measurable` with the reason. "Different accounts: use both"
    is not compared (two accounts). Returns rows {period, result, detail, question?}."""
    twins = {x["file_id"]: x for x in bank_files}
    rows: list[dict] = []
    for pair in sorted(bank_sources, key=lambda x: (x["bank_book"], x["bank_statement"])):
        if pair["choice"] not in ("statement", "ledger"):
            continue
        feed_id, other_id = ((pair["bank_statement"], pair["bank_book"]) if pair["choice"] == "statement"
                             else (pair["bank_book"], pair["bank_statement"]))
        feed, other = twins.get(feed_id), twins.get(other_id)
        for p in fiscal_years:
            in_feed, in_other = bool(feed and p in feed["periods"]), bool(other and p in other["periods"])
            if not in_feed and not in_other:
                continue
            base = {"feeding_file": feed_id, "other_file": other_id, "choice": pair["choice"]}
            if not (in_feed and in_other):
                rows.append({"period": p, "result": "not_measurable",
                             "detail": dict(base, reason="only one of the two files covers this year "
                                                         f"({feed_id if in_feed else other_id})")})
                continue
            a, b = feed["periods"][p], other["periods"][p]
            detail = dict(base)
            missing = False
            ok = True
            for k in ("money_in", "money_out", "closing"):
                va = D(a[k]) if a.get(k) is not None else None
                vb = D(b[k]) if b.get(k) is not None else None
                detail[f"feeding_{k}"], detail[f"other_{k}"] = va, vb
                if va is None or vb is None:
                    detail[f"difference_{k}"] = None
                    missing, ok = True, False
                else:
                    detail[f"difference_{k}"] = va - vb
                    ok = ok and va == vb
            row = {"period": p, "result": "pass" if ok else "fail", "detail": detail}
            if not ok:
                detail["reason"] = ("a balance or total is missing in one of the two files" if missing
                                    else "the two files of this bank account do not agree")
                row["question"] = gap_question(
                    "BANK-TWIN", f"xtest:BANK-TWIN@{p}:{feed_id}|{other_id}",
                    "The bank book and the bank statement of this account do not agree for this fiscal year. What "
                    "should happen?")
            rows.append(row)
    return rows


def x12_uncovered_year(flow: dict | None) -> tuple[str, dict]:
    """Owner decision B (2026-10-20): X-12 for a year the related party's ledger does not cover. Blocks when the bank
    shows money with the party that year on either side (so equal money in and out, net zero, still blocks); with none,
    nothing is there to reconcile (`not_measurable`). Never treats the missing ledger year as zero."""
    f_in = D(flow["money_in"] or "0") if flow else ZERO
    f_out = D(flow["money_out"] or "0") if flow else ZERO
    if f_in or f_out:
        return "fail", {"bank_money_in": f_in, "bank_money_out": f_out, "bank_net": f_in - f_out,
                        "reason": "the bank shows money with the related party in a year its ledger does not cover"}
    return "not_measurable", {"reason": "the related party's ledger does not cover this year and the bank shows no "
                                        "money with the party"}


GO_AHEAD = "go_ahead"   # owner decision E: the recorded answer to a no-bank-records question


def xtest_settled(x: dict) -> bool:
    """A blocking X-test row G8 accepts. Owner decision E (2026-10-20): a row is not_measurable only by a named
    person's recorded "go ahead" for a year with no bank records; that row counts as settled here, never as passed (it
    is listed for sign-off). Also used by step 13 (O2) on the final model (Task G3)."""
    return x["result"] == "pass" or (x["result"] == "not_measurable" and bool(x["detail"].get("go_ahead_facts")))


def _plain(v: Any) -> Any:
    if isinstance(v, Decimal):
        return fixed(v, 6)
    if isinstance(v, (list, tuple)):
        return [_plain(x) for x in v]
    return v


def no_bank_years(metrics: dict, fiscal_years: list[str], facts: list[dict],
                  job_id: str | None) -> tuple[list[str], dict[str, str]]:
    """Owner decision E: the fiscal years with no bank records, and those a named person said to go ahead without
    (year -> the answer's fact id)."""
    no_bank = [p for p in fiscal_years if (metrics.get(("money_out", p)) or {}).get("reason") == "source_missing"]
    went_ahead: dict[str, str] = {}
    for f in facts:
        for p in no_bank:
            if (f["kind"] == "question_answer" and f["status"] == "active" and f.get("recorded_by")
                    and f.get("job_id") == job_id and job_id is not None
                    and f["subject"] == f"xtest:no_bank_records@{p}" and (f.get("value") or {}).get("v") == GO_AHEAD):
                went_ahead.setdefault(p, f["fact_id"])
    return no_bank, went_ahead


def _accepted_detail(went_ahead: dict[str, str], years: list[str]) -> dict:
    return {"reason": "no bank records for this period; a named person chose to go ahead without them",
            "years_without_bank_records": years, "go_ahead_facts": [went_ahead[y] for y in years]}


def identity_rows(metrics: dict, tables: dict, fiscal_years: list[str], facts: list[dict], *, operating: set[str],
                  job_id: str | None = None) -> list[dict[str, Any]]:
    """Step 8's identities (04 §3 step 8 gate, §10.5): X-01 categories = money out (and operating categories =
    operating spend), X-02 the in/out splits, X-03 sales by month, X-04 sources = uses (opening + in − out = closing)
    for every fiscal year and ALL, and the cash X-05 closing = next opening between years. `metrics` is
    {(id, period): figure}; `tables` the model's tables (category_out, category_in, month_wise by period). Called by
    run_xtests (step 8) and by step 13 on the final model (Task G3)."""
    out: list[dict[str, Any]] = []

    def add(xid: str, period: str, kind: str, result: str, **detail: Any) -> None:
        out.append({"id": xid, "period": period, "type": kind, "result": result,
                    "detail": {k: _plain(v) for k, v in detail.items()}})

    no_bank, went_ahead = no_bank_years(metrics, fiscal_years, facts, job_id)

    def gap_years(period: str) -> list[str]:
        return [y for y in no_bank if period == "ALL" or y == period]

    def accepted(years: list[str]) -> bool:
        return bool(years) and all(y in went_ahead for y in years)

    def accepted_detail(years: list[str]) -> dict:
        return _accepted_detail(went_ahead, years)

    for p in fiscal_years + ["ALL"]:
        gaps = gap_years(p)
        if accepted(gaps):
            for xid in ("X-01", "X-02", "X-04"):
                add(xid, p, "block", "not_measurable", **accepted_detail(gaps))
            result, detail = x03_row(metrics, tables["month_wise"][p], p)
            add("X-03", p, "block", result, **detail)
            continue
        cat_out = tables["category_out"][p]
        cat_in = tables["category_in"][p]
        sum_out = sum((D(r["amount"]) for r in cat_out), ZERO)
        sum_in = sum((D(r["amount"]) for r in cat_in), ZERO)
        op_cats = sum((D(r["amount"]) for r in cat_out if r["key"] in operating), ZERO)
        money_out, money_in = _v(metrics, "money_out", p), _v(metrics, "money_in", p)
        op_spend = _v(metrics, "operating_spend", p)
        ok = money_out is not None and sum_out == money_out and op_spend is not None and op_cats == op_spend
        add("X-01", p, "block", "pass" if ok else "fail", sum_of_categories=sum_out, money_out=money_out,
            sum_of_operating_categories=op_cats, operating_spend=op_spend)
        if p in no_bank:   # decision E: one question per year with no bank records
            out[-1]["detail"]["reason"] = "no bank records cover this year"
            out[-1]["question"] = gap_question(
                "X-01", f"xtest:no_bank_records@{p}",
                "No bank records cover this fiscal year, so money in and out cannot be checked for it. What should "
                "happen?", "Go ahead without this year's bank records: its bank figures stay \"not measurable\" (a "
                            "named person decides; listed for sign-off)")
        ok = money_in is not None and money_out is not None and sum_in == money_in and sum_out == money_out
        add("X-02", p, "block", "pass" if ok else "fail", sum_in_split=sum_in, money_in=money_in,
            sum_out_split=sum_out, money_out=money_out)
        # no sales figure on either side: nothing to compare (N5; C7 #28), never a "fail" (golden run 2026-10-28)
        result, detail = x03_row(metrics, tables["month_wise"][p], p)
        add("X-03", p, "block", result, **detail)
        o, c = _v(metrics, "opening_cash", p), _v(metrics, "closing_cash", p)
        i, u = _v(metrics, "bank_in_total", p), _v(metrics, "bank_out_total", p)
        ok = None not in (o, c, i, u) and o + i - u == c
        add("X-04", p, "block", "pass" if ok else "fail", opening=o, receipts=i, payments=u, closing=c)

    for a, b in zip(fiscal_years, fiscal_years[1:]):
        c, o = _v(metrics, "closing_cash", a), _v(metrics, "opening_cash", b)
        gaps = [y for y in (a, b) if y in no_bank]
        if accepted(gaps):
            add("X-05", f"{a}->{b}", "block", "not_measurable", closing=c, next_opening=o, **accepted_detail(gaps))
            continue
        add("X-05", f"{a}->{b}", "block", "pass" if c is not None and c == o else "fail", closing=c, next_opening=o)
    return out


def x20_rows(metrics: dict, fiscal_years: list[str], ratio_bases: dict[str, str]) -> list[dict[str, Any]]:
    """X-20 (04 §10.5; E2E C3, ND-05): a ratio is printed only on a valid base. For each fiscal year, every ratio metric
    the engines printed must have its registered base measured and above zero; a ratio printed on a zero, negative or
    not-measurable base blocks. A ratio the engines withheld (not measurable) is correct and passes. Checks the agreed
    output only: both engines withhold such a ratio themselves."""
    rows = []
    for period in fiscal_years:
        checked, bad = [], []
        for ratio_id, base_id in sorted(ratio_bases.items()):
            ratio = metrics.get((ratio_id, period))
            if ratio is None or ratio.get("value") is None or ratio.get("status") == "not_measurable":
                continue
            checked.append(ratio_id)
            base = metrics.get((base_id, period)) or {}
            if base.get("value") is None or base.get("status") == "not_measurable" or D(base["value"]) <= 0:
                bad.append(ratio_id)
        rows.append({"id": "X-20", "period": period, "type": "block", "result": "fail" if bad else "pass",
                     "detail": {"ratios_printed": checked, "printed_on_bad_base": bad}})
    return rows


PAY_RUN_STANDARDS = {12: "monthly", 26: "fortnightly", 52: "weekly"}
PAY_RUN_CAVEAT = {1: "This period holds an extra pay run", -1: "This period is missing a pay run"}


def pay_run_rows(metrics: dict, fiscal_years: list[str]) -> list[tuple[str, dict]]:
    """X-21 per fiscal year with a pay-run count: the nearest standard and the runs over (+1) or under (-1) it; any
    other difference is 0 (no clear standard, no question)."""
    out = []
    for p in fiscal_years:
        fig = metrics.get(("pay_run_count", p))
        if not fig or fig.get("status") == "not_measurable" or fig.get("value") is None:
            continue
        n = int(D(fig["value"]))
        std = min(PAY_RUN_STANDARDS, key=lambda k: abs(k - n))
        off = n - std
        out.append((p, {"pay_runs": n, "standard": std, "frequency": PAY_RUN_STANDARDS[std],
                        "extra": off if abs(off) == 1 else 0}))
    return out


def run_xtests(payload: dict, *, fiscal_years: list[str], facts: list[dict], tolerance: Decimal,
               interest_band: tuple[Decimal, Decimal], x07_drop: Decimal, matched_share_floor: Decimal,
               operating: set[str], step7_x17: list[dict], doc_types: set[str],
               tb_files: dict[str, str] | None = None, bs_files: dict[str, str] | None = None,
               x11_tolerance: Decimal | None = None,
               period_range: Callable[[str], tuple[date, date]] | None = None,
               bank_files_overlap: bool = False, ledger_names: dict[str, str] | None = None,
               related_ledgers: list[dict] | None = None, bank_sources: list[dict] | None = None,
               job_id: str | None = None, pc_ledgers: list[dict] | None = None,
               customer_ledgers: list[dict] | None = None,
               physical_ranges: list[dict] | None = None,
               pl_files: dict[str, list[str] | None] | None = None,
               ratio_bases: dict[str, str] | None = None) -> list[dict[str, Any]]:
    """`doc_types`: the document types of the locked files (step 6 manifest). `tb_files`: each trial balance's
    confirmed "as at" date (ISO), or "" when no one dated it (A2: not used). `period_range`: a period id's dates.
    `bank_files_overlap`: two bank statements cover the same days (two accounts the files cannot tell apart).
    `ledger_names`: each account ledger's printed name, normalised (file id -> name). `related_ledgers`: the account
    ledgers whose printed name matches an active related-party fact: {file_id, party, party_key} (party_key = that
    party's key on the bank lines, or None). `bank_sources`: step 7's bank-source choices ({bank_book,
    bank_statement, choice}). `job_id`: this job, for the person's recorded "go ahead" answers (decision E).
    `pc_ledgers`: the account ledgers a person classed `packing_credit_loan`: {file_id, party_key} (party_key = the
    key the ledger's printed name has on the bank lines, or None when no bank line names it). `physical_ranges`: X-10's
    ranges from the client's industry config (04 §10.7; owner 2026-10-26), or None when it has none.
    `pl_files`: each used P&L file's month-ends (contract v30 `inputs.pl_months`; None = not by month).
    `bs_files`: each balance sheet's confirmed "as at" date (ISO), or "" when no one dated it (contract v31, BS-BANK)."""
    metrics = {(m["id"], m["period"]): m for m in payload["metrics"]}
    tables = payload["tables"]
    out: list[dict[str, Any]] = []

    def plain(v: Any) -> Any:
        if isinstance(v, Decimal):
            return fixed(v, 6)
        if isinstance(v, (list, tuple)):
            return [plain(x) for x in v]
        return v

    def add(xid: str, period: str, kind: str, result: str, **detail: Any) -> None:
        out.append({"id": xid, "period": period, "type": kind, "result": result,
                    "detail": {k: plain(v) for k, v in detail.items()}})

    # Owner decision E (2026-10-20): a fiscal year with no bank records blocks X-01, X-02, X-04 and the cash X-05 and
    # raises a question; only a named person's recorded "go ahead" answer for this job and that year turns those rows
    # into not_measurable (never pass: the year is not reconciled). The year's bank figures stay not_measurable.
    # The identities X-01 … X-05 (cash) are identity_rows(), which step 13 also re-runs on the final model (Task G3).
    no_bank, went_ahead = no_bank_years(metrics, fiscal_years, facts, job_id)

    def gap_years(period: str) -> list[str]:
        return [y for y in no_bank if period == "ALL" or y == period]

    def accepted(years: list[str]) -> bool:
        return bool(years) and all(y in went_ahead for y in years)

    def accepted_detail(years: list[str]) -> dict:
        return _accepted_detail(went_ahead, years)

    out += identity_rows(metrics, tables, fiscal_years, facts, operating=operating, job_id=job_id)

    # X-05 for every ledger (owner decision 2026-10-17): for a ledger split across files, each year's closing equals the
    # next year's opening, exactly; a ledger in one file is one continuous file. Figures from both engines (§7 ledgers).
    ledger_names = ledger_names or {}
    by_name: dict[str, list[dict]] = {}
    for led in payload.get("ledgers", []):
        by_name.setdefault(ledger_names.get(led["file_id"], led["file_id"]), []).append(led)
    for name, leds in sorted(by_name.items()):
        files = sorted(x["file_id"] for x in leds)
        for a, b in zip(fiscal_years, fiscal_years[1:]):
            at_a = [x for x in leds if a in x["periods"]]
            at_b = [x for x in leds if b in x["periods"]]
            if not at_a or not at_b:
                continue
            if len(at_a) > 1 or len(at_b) > 1:
                add("X-05", f"{a}->{b}", "block", "fail", ledger=name, files=files,
                    reason="two files of this ledger cover the same year")
                continue
            c, o = D(at_a[0]["periods"][a]["closing"]), D(at_b[0]["periods"][b]["opening"])
            add("X-05", f"{a}->{b}", "block", "pass" if c == o else "fail", ledger=name, files=files,
                one_file="yes" if len(leds) == 1 else "no", closing=c, next_opening=o)
        # Owner decision A (2026-10-20): a year between this ledger's covered years that no file covers blocks (never
        # treated as no activity, N5) and raises decision A3's question (K1).
        covered = [i for i, y in enumerate(fiscal_years) if any(y in x["periods"] for x in leds)]
        for i in range(covered[0] + 1, covered[-1]) if covered else ():
            y = fiscal_years[i]
            if i in covered:
                continue
            before = max(j for j in covered if j < i)
            after = min(j for j in covered if j > i)
            prev_y, next_y = fiscal_years[before], fiscal_years[after]
            c = next(D(x["periods"][prev_y]["closing"]) for x in leds if prev_y in x["periods"])
            o = next(D(x["periods"][next_y]["opening"]) for x in leds if next_y in x["periods"])
            add("X-05", y, "block", "fail", ledger=name, files=files, missing_year=y, closing_before=c,
                closing_before_year=prev_y, opening_after=o, opening_after_year=next_y,
                reason="no file of this ledger covers this year")
            out[-1]["question"] = gap_question(
                "X-05", f"xtest:X-05@{y}:{name}",
                "No file of this ledger covers this fiscal year, so its balances cannot be carried across it. What "
                "should happen?")

    # X-06: interest / rate ~ average loan balance, compared with the debt from a lender statement
    rate_fact = next((f for f in facts if f["kind"] == "rate" and f["status"] == "active"
                      and "rate" in f["subject"]), None)
    for p in fiscal_years:
        interest = _v(metrics, "interest_cost", p)
        debt = _v(metrics, "debt_outstanding", p)
        if not interest:
            add("X-06", p, "question", "not_measurable", reason="no interest paid in the period")
            continue
        rates = [D(rate_fact["value"]["v"])] if rate_fact else list(interest_band)
        implied = [(interest / r).quantize(Decimal("0.01")) for r in rates]
        tag = "D" if rate_fact else "A"
        detail = {"interest_cost": interest, "rate_source": rate_fact["fact_id"] if rate_fact else "industry band (A)",
                  "implied_average_balance": [fixed(x, 2) for x in implied], "tag": tag}
        if debt is None:
            add("X-06", p, "question", "question", debt_outstanding=None,
                note="Debt outstanding needs the lender's statement; interest paid implies the balance shown.", **detail)
        else:
            lo, hi = min(implied) * (1 - tolerance), max(implied) * (1 + tolerance)
            add("X-06", p, "question", "pass" if lo <= debt <= hi else "question", debt_outstanding=debt, **detail)

    # X-07: net borrowing up two years running while interest falls more than the set share
    if len(fiscal_years) >= 2:
        a, b = fiscal_years[-2], fiscal_years[-1]
        nb_a, nb_b = _v(metrics, "net_borrowing_flow", a), _v(metrics, "net_borrowing_flow", b)
        i_a, i_b = _v(metrics, "interest_cost", a), _v(metrics, "interest_cost", b)
        flagged = (None not in (nb_a, nb_b, i_a, i_b) and nb_a > 0 and nb_b > 0 and i_a > 0
                   and (i_a - i_b) > i_a * x07_drop)
        add("X-07", f"{a}->{b}", "question", "question" if flagged else "pass", net_borrowing=[nb_a, nb_b] if None not in (nb_a, nb_b) else None,
            interest=[i_a, i_b] if None not in (i_a, i_b) else None)

    # X-08: collections <= invoiced + opening receivables (04 §10.5), per paying customer (owner, 2026-10-24): the
    # opening receivable is the opening balance on the year's first day of that customer's locked account ledger (class
    # receivables) whose recorded covered period includes that day; a paying customer without one keeps the check
    # not measurable, with the reason. A customer paid more than invoiced plus what it owed blocks.
    by_party: dict[str, list[dict]] = {}
    for led in customer_ledgers or []:
        if led["party_key"]:
            by_party.setdefault(led["party_key"], []).append(led)
    ledger_rows = {x["file_id"]: x for x in payload.get("ledgers", [])}
    for p in fiscal_years:
        cc = _v(metrics, "customer_collections", p)
        if cc is None:
            add("X-08", p, "block", "not_measurable", reason="customer collections are not measurable for this period")
            continue
        missing, uncovered, two, rows = [], [], [], []
        for r in tables.get("party_collections", {}).get(p, []):
            leds = by_party.get(r["key"], [])
            if not leds:
                missing.append(r["key"] or "a payer with no name")
                continue
            if len(leds) > 1:
                two.append(r["key"])
                continue
            led = leds[0]
            periods = ledger_rows[led["file_id"]]["periods"]
            # the balance on the year's first day: the year's opening when the ledger has lines in it, else the closing
            # of the latest earlier year it has lines in (no line lies between them)
            earlier = [y for y in fiscal_years[:fiscal_years.index(p)] if y in periods]
            if p not in led["covers_first_day"] or (p not in periods and not earlier):
                uncovered.append(r["key"])
                continue
            o = D(periods[p]["opening"]) if p in periods else D(periods[earlier[-1]]["closing"])
            opening = o if led["side"] == "Dr" else -o            # what the customer owed, Dr positive
            if r["collections"] is None or r["invoiced"] is None:
                missing.append(r["key"])
                continue
            c, i = D(r["collections"]), D(r["invoiced"])
            rows.append({"party_key": r["key"], "collections": fixed(c, 6), "invoiced": fixed(i, 6),
                         "opening_receivable": fixed(opening, 6), "ledger": led["file_id"], "ok": c <= i + opening})
        if missing or uncovered or two:
            reason = "; ".join(x for x in (
                f"no locked customer ledger for {', '.join(missing)}" if missing else "",
                f"the customer ledger's recorded period does not include the year's first day for {', '.join(uncovered)}"
                if uncovered else "",
                f"more than one customer ledger for {', '.join(two)}" if two else "") if x)
            add("X-08", p, "block", "not_measurable", reason=reason, customer_collections=cc, customers=rows)
            continue
        add("X-08", p, "block", "pass" if all(x["ok"] for x in rows) else "fail", customer_collections=cc,
            customers=rows)

    # X-09: share of customer receipts matched to invoices (by value)
    # fx_realised_rate (04's second part): there is still no reference rate source, so it stays not_measurable, but
    # the reason must be true. When a person recorded sales exchange rates (client_facts kind `rate`, subject
    # sales_rate:<file_id>:<currency>), the files DO carry foreign-currency sales; say so and list the facts so the
    # reviewer sees the gap (MVP demo 2026-11-19: EUR and USD registers; owner to confirm).
    fx_facts = sorted(f["fact_id"] for f in facts if f.get("kind") == "rate" and f.get("status") == "active"
                      and str(f.get("subject", "")).startswith("sales_rate:"))
    fx_currencies = sorted({str(f["subject"]).split(":", 2)[2] for f in facts if f.get("kind") == "rate"
                            and f.get("status") == "active" and str(f.get("subject", "")).startswith("sales_rate:")
                            and str(f["subject"]).count(":") >= 2})
    if fx_facts:
        fx_detail = {"result": "not_measurable", "foreign_currency_sales": "yes", "currencies": fx_currencies,
                     "rate_facts": fx_facts,
                     "reason": "the sales files carry foreign-currency amounts at rates a person recorded, but no "
                               "reference exchange rate is set, so the rates used cannot be compared with market "
                               "rates; a reviewer should look at this"}
    else:
        fx_detail = {"result": "not_measurable", "reason": "the files carry no foreign-currency amounts and no "
                     "reference exchange rate is set, so the realised rate cannot be checked"}
    for p in fiscal_years + ["ALL"]:
        share = _v(metrics, "collections_matched_share", p)
        res = "not_measurable" if share is None else ("question" if share < matched_share_floor else "pass")
        add("X-09", p, "question", res, matched_share=fixed(share, 10) if share is not None else None,
            floor=fixed(matched_share_floor, 2), matches=len(payload["matching"]["matches"]),
            unmatched_receipts=len(payload["matching"]["unmatched_receipts"]),
            # 04's second part (owner, 2026-10-24): no reference rate source; the reason now reflects recorded rates
            fx_realised_rate=dict(fx_detail))

    # X-16: what funded each net repayment (04 §10.5, lesson 14; owner's answers 2026-10-23): for every fiscal year and
    # all years with net borrowing below zero, the sources-and-uses table must be built and tie exactly; code writes a
    # fixed finding that states the tie only (no causal split), every figure a placeholder. Blocks only when the table
    # cannot be built; the storyline check is steps 12-13's.
    su = sources_uses.build(payload)
    for p in fiscal_years + ["ALL"]:
        gaps = gap_years(p)
        if accepted(gaps):      # a year with no bank records a person accepted: as X-04, nothing to tie
            add("X-16", p, "block", "not_measurable", **accepted_detail(gaps))
            continue
        nb = _v(metrics, "net_borrowing_flow", p)
        if nb is None:
            add("X-16", p, "block", "not_measurable", reason="net borrowing is not measurable for this period")
            continue
        if nb >= 0:
            add("X-16", p, "block", "pass", net_borrowing_flow=nb, reason="no net repayment in this period")
            continue
        rows = su.get(p)
        diff = sources_uses.difference(rows) if rows is not None else None
        if rows is None or diff is None or diff != 0:
            add("X-16", p, "block", "fail", net_borrowing_flow=nb, table="sources_uses",
                difference=fixed(diff, 6) if diff is not None else None,
                reason=("the sources-and-uses table is missing a figure" if diff is None
                        else "the sources-and-uses table does not tie"))
            continue
        add("X-16", p, "block", "pass", net_borrowing_flow=nb, table="sources_uses", difference=fixed(diff, 6),
            finding=x16_finding(p, {m for m in X16_PARTS if _v(metrics, m, p) is not None}))

    # X-18: possible duplicate payments (04 §10.5; 11 §3.6 spec D-1, contract v15): any repeat raises a question
    pairs = payload.get("possible_duplicate_payments", [])
    for p in fiscal_years + ["ALL"]:
        count = _v(metrics, "duplicate_payment_count", p)
        if count is None:
            add("X-18", p, "question", "not_measurable", reason="no bank statement covers this period")
            continue
        if p == "ALL":
            inside = pairs
        elif period_range is None:   # no period dates given: the pairs are listed under ALL only
            inside = None
        else:
            start, end = period_range(p)
            inside = [x for x in pairs if start <= date.fromisoformat(x["later_date"]) <= end]
        add("X-18", p, "question", "question" if count > 0 else "pass",
            duplicate_payment_amount=_v(metrics, "duplicate_payment_amount", p), duplicate_payment_count=count,
            pairs=inside)

    # X-19: segment days to get paid (04 §10.5; owner 2026-10-24: a planted test, not a job check). In a job it reports
    # pass with the value-weighted figure per segment; development-and-testing/tests/steps78/test_segments.py plants the case 04 describes.
    for p in fiscal_years + ["ALL"]:
        rows = tables.get("days_to_get_paid_by_segment", {}).get(p, [])
        add("X-19", p, "block", "pass", by_segment={r["key"]: r["days"] for r in rows})

    # X-21: pay runs per fiscal year (04 §10.5, 09 §pack check; draft rule, owner 2026-12-03 od-1203-6). The frequency is
    # inferred from the count: the nearest of monthly 12, fortnightly 26, weekly 52. One run more or fewer than that
    # raises a question (never a block) and step 8 puts the caveat on every payroll figure of that year (efm.build).
    for p, detail in pay_run_rows(metrics, fiscal_years):
        add("X-21", p, "question", "question" if detail["extra"] else "pass", **detail)

    # X-10: units per shipment within the industry's physical range (owner 2026-10-26: the range from the client's
    # industry config, 04 §10.7; shipments = the `per` unit's quantity printed on the period's sales-invoice lines,
    # units_by_type; nothing converted, R-040)
    for p in fiscal_years:
        units = metrics.get(("units_sold", p))   # a count: kept exactly as the model holds it, never money-formatted
        base = {"units_sold": units["value"] if units else None}
        if not physical_ranges:
            add("X-10", p, "question", "not_measurable", **base,
                reason="no physical range per shipment is set for this client's industry")
            continue
        by_unit = {r["unit"]: D(r["units"]) for r in payload["units_by_type"][p]["rows"]}
        for rng in physical_ranges:
            detail = dict(base, range_id=rng["id"], range=[rng["min"], rng["max"]], range_source=rng["source"],
                          confirmed_by=rng["confirmed_by"], unit=rng["unit"], per=rng["per"])
            qty, ships = by_unit.get(rng["unit"]), by_unit.get(rng["per"])
            if not qty or not ships or ships <= 0:
                add("X-10", p, "question", "not_measurable", **detail, units=qty, shipments=ships,
                    reason=f"the sales lines of this period print no {rng['unit'] if not qty else rng['per']} quantity")
                continue
            per = (qty / ships).quantize(Decimal("1e-10"), ROUND_HALF_EVEN)
            inside = D(rng["min"]) <= per <= D(rng["max"])
            add("X-10", p, "question", "pass" if inside else "question", **detail, units=qty, shipments=ships,
                per_shipment=fixed(per, 10))

    # X-11: register revenue vs P&L revenue vs tax returns (block when a TB or return is present, else question)
    present = sorted(set(REVENUE_SOURCES) & doc_types)
    # statements: comparison not built yet (contract v30: the P&L is compared with pl_income, x11_pl below)
    others = [k for k in present if k not in ("trial_balance", "profit_and_loss")]
    tb_files = tb_files or {}
    dated = {fid: date.fromisoformat(d) for fid, d in tb_files.items() if d}
    quarters = [q for q in payload["periods"] if "Q" in q]

    def tbs_in(period: str) -> list[str]:
        start, end = period_range(period)
        return sorted(fid for fid, d in dated.items() if start <= d <= end)

    def x11_pl(p: str, rev: Decimal | None, not_compared: list[str]) -> None:
        """No trial balance: the register's revenue against the P&L's income (`pl_income`) for the whole fiscal year,
        a question check as before. The P&L must hold every month of the year (a part-year comparison is not built,
        as for the trial balance) and only one P&L may hold a month of it (their figures would add up)."""
        files = pl_files or {}
        if not any(files.values()):   # no P&L month was worked out: nothing to compare with
            add("X-11", p, "question", "not_measurable", revenue_invoiced=rev,
                **({"not_compared": not_compared} if not_compared else {}),
                reason="the P&L is not by month" if files else "no P&L covers this year")
            return
        start, end = period_range(p)
        months = {date(y, m, 1) for y in range(start.year, end.year + 1) for m in range(1, 13)
                  if start <= date(y, m, 1) <= end}
        detail: dict[str, Any] = {"revenue_invoiced": rev}
        if not_compared:
            detail["not_compared"] = not_compared
        holding = sorted(fid for fid, ms in files.items()
                         if ms and any(date.fromisoformat(x).replace(day=1) in months for x in ms))
        if len(holding) > 1:
            add("X-11", p, "question", "question", **detail, pl_files=holding, reason="more than one P&L holds a month "
                "of this year, so their figures would add up; a person must say which one to use")
        elif not holding:
            add("X-11", p, "question", "not_measurable", **detail,
                reason="the P&L is not by month" if any(ms is None for ms in files.values()) else
                "no P&L covers this year")
        elif not months <= {date.fromisoformat(x).replace(day=1) for x in files[holding[0]]}:
            add("X-11", p, "question", "not_measurable", **detail, pl_files=holding,
                reason="the P&L does not cover the whole year; a part-year comparison is not built")
        else:
            income = _v(metrics, "pl_income", p)
            detail.update(pl_files=holding, pl_income=income)
            if rev is None or income is None:
                add("X-11", p, "question", "question", **detail, reason="a revenue figure could not be worked out")
                return
            c = x11_compare(rev, income, x11_tolerance)
            detail.update(difference=c["difference"], difference_share=c["difference_share"],
                          allowed_share=fixed(x11_tolerance, 4), within_tolerance=c["within_tolerance"])
            if not_compared:
                add("X-11", p, "question", "question", **detail,
                    reason="comparing the register's revenue with the statements is not built yet")
            else:
                add("X-11", p, "question", "pass" if c["result"] == "pass" else "question", **detail)

    if "trial_balance" not in doc_types:
        for p in fiscal_years:
            rev = _v(metrics, "revenue_invoiced", p)
            if not present:
                add("X-11", p, "question", "not_measurable", revenue_invoiced=rev,
                    reason="no P&L, trial balance or tax return is in the files to compare the register's revenue with")
            elif "profit_and_loss" in present:   # contract v30 (proposal 2026-10-28): register revenue vs pl_income
                x11_pl(p, rev, [k for k in present if k != "profit_and_loss"])
            else:
                add("X-11", p, "question", "question", revenue_invoiced=rev, compare_with=present,
                    reason="comparing the register's revenue with these files is not built yet")
    for p in (fiscal_years if "trial_balance" in doc_types else []):
        rev = _v(metrics, "revenue_invoiced", p)
        if "profit_and_loss" in present:   # contract v30: the P&L comparison is a question row next to the TB's block
            x11_pl(p, rev, others)
        detail: dict[str, Any] = {"revenue_invoiced": rev}
        if others:
            detail["not_compared"] = others
        if not dated:
            add("X-11", p, "block", "fail" if others else "not_measurable", **detail,
                reason=("comparing the register's revenue with these files is not built yet" if others else
                        "the trial balance is not used: no one confirmed its date (listed for sign-off)"))
            continue
        _, fy_end = period_range(p)
        q4 = next(q for q in quarters if q.startswith(p + "Q") and period_range(q)[1] == fy_end)
        in_year, at_end = tbs_in(p), tbs_in(q4)
        detail["trial_balances"] = in_year
        if len(at_end) > 1:
            add("X-11", p, "block", "fail", **detail, reason="more than one trial balance is dated in the last "
                "quarter, so their figures would add up; a person must say which one to use")
        elif not at_end or dated[at_end[0]] != fy_end:
            add("X-11", p, "block", "not_measurable", **detail,
                reason=("no trial balance is dated in this year" if not in_year else
                        "the trial balance is not as at the end of the year; a part-year comparison is not built"))
        else:
            unclassified = _v(metrics, "tb_unclassified_lines", q4) or ZERO
            books = _v(metrics, "tb_revenue", q4)
            detail.update(trial_balance_revenue=books, as_at=fy_end.isoformat())
            if unclassified > 0:
                add("X-11", p, "block", "fail", **detail, unclassified_lines=fixed(unclassified, 0),
                    reason="some trial-balance accounts have no class yet, so the books' revenue is incomplete")
            elif not _v(metrics, "tb_revenue_lines", q4):
                add("X-11", p, "block", "fail", **detail, reason="no trial-balance account is classed as revenue")
            elif rev is None or books is None:
                add("X-11", p, "block", "fail", **detail, reason="a revenue figure could not be worked out")
            else:
                c = x11_compare(rev, books, x11_tolerance)
                detail.update(difference=c["difference"], difference_share=c["difference_share"],
                              allowed_share=fixed(x11_tolerance, 4), within_tolerance=c["within_tolerance"])
                if others:
                    add("X-11", p, "block", "fail", **detail,
                        reason="comparing the register's revenue with the statements is not built yet")
                else:
                    add("X-11", p, "block", c["result"], **detail)
                if c["result"] == "fail":   # owner decision A3: above the allowed difference it is also a question
                    out[-1]["question"] = dict(X11_QUESTION, subject=f"xtest:X-11@{p}")

    # TB-BANK (owner decision A3 (c)): the trial balance's bank accounts tie to the bank statement's balance on the
    # trial balance's date, exactly (zero tolerance, like every tie: N7, 04 A-07). One row per dated trial balance.
    for fid, d in sorted(dated.items()):
        q = next((x for x in quarters if period_range(x)[0] <= d <= period_range(x)[1]), None)
        detail = {"trial_balance": fid, "as_at": d.isoformat()}
        if q is None:
            add("TB-BANK", d.isoformat(), "block", "not_measurable", **detail,
                reason="the trial balance is dated outside the job's periods")
            continue
        detail["quarter"] = q
        if period_range(q)[1] != d:
            add("TB-BANK", q, "block", "not_measurable", **detail, reason="the trial balance is not as at a quarter "
                "or year end; the bank balance on other dates is not worked out yet")
        elif len(tbs_in(q)) > 1:
            add("TB-BANK", q, "block", "fail", **detail, reason="more than one trial balance is dated in this quarter, "
                "so their figures would add up; a person must say which one to use")
        elif (_v(metrics, "tb_unclassified_lines", q) or ZERO) > 0:
            add("TB-BANK", q, "block", "fail", **detail,
                reason="some trial-balance accounts have no class yet, so its bank balance is incomplete")
        elif not _v(metrics, "tb_bank_lines", q):
            add("TB-BANK", q, "block", "not_measurable", **detail, reason="no trial-balance account is classed as bank")
        elif bank_files_overlap:
            add("TB-BANK", q, "block", "not_measurable", **detail, reason="two bank statements cover the same days "
                "and the files carry no account number to tell them apart")
        elif _v(metrics, "closing_cash", q) is None:
            add("TB-BANK", q, "block", "not_measurable", **detail, reason="no bank statement covers that date")
        else:
            books, bank = _v(metrics, "tb_bank_balance", q), _v(metrics, "closing_cash", q)
            add("TB-BANK", q, "block", "pass" if books == bank else "fail", **detail,
                trial_balance_bank=books, bank_statement_balance=bank, difference=books - bank)

    # BS-BANK (contract v31; built as TB-BANK, 2026-10-29, for the owner to confirm): the balance sheet's lines classed
    # bank tie to the bank statement's balance on the balance sheet's date, exactly. One row per dated balance sheet.
    bs_dated = {fid: date.fromisoformat(d) for fid, d in (bs_files or {}).items() if d}
    for fid, d in sorted(bs_dated.items()):
        q = next((x for x in quarters if period_range(x)[0] <= d <= period_range(x)[1]), None)
        detail = {"balance_sheet": fid, "as_at": d.isoformat()}
        if q is None:
            add("BS-BANK", d.isoformat(), "block", "not_measurable", **detail,
                reason="the balance sheet is dated outside the job's periods")
            continue
        detail["quarter"] = q
        start, end = period_range(q)
        if end != d:
            add("BS-BANK", q, "block", "not_measurable", **detail, reason="the balance sheet is not as at a quarter "
                "or year end; the bank balance on other dates is not worked out yet")
        elif len([x for x, y in bs_dated.items() if start <= y <= end]) > 1:
            add("BS-BANK", q, "block", "fail", **detail, reason="more than one balance sheet is dated in this "
                "quarter, so their figures would add up; a person must say which one to use")
        elif (_v(metrics, "bs_unclassified_lines", q) or ZERO) > 0:
            add("BS-BANK", q, "block", "fail", **detail,
                reason="some balance-sheet lines have no class yet, so its bank balance is incomplete")
        elif not _v(metrics, "bs_bank_lines", q):
            add("BS-BANK", q, "block", "not_measurable", **detail, reason="no balance-sheet line is classed as bank")
        elif bank_files_overlap:
            add("BS-BANK", q, "block", "not_measurable", **detail, reason="two bank statements cover the same days "
                "and the files carry no account number to tell them apart")
        elif _v(metrics, "closing_cash", q) is None:
            add("BS-BANK", q, "block", "not_measurable", **detail, reason="no bank statement covers that date")
        else:
            books, bank = _v(metrics, "bs_bank_balance", q), _v(metrics, "closing_cash", q)
            add("BS-BANK", q, "block", "pass" if books == bank else "fail", **detail,
                balance_sheet_bank=books, bank_statement_balance=bank, difference=books - bank)

    # X-12 (owner decision 2026-10-17): for each fiscal year, the change in the related party's ledger over the year,
    # in money terms (credits - debits: money received from the party is a credit on its ledger), equals the bank's
    # money in minus money out with that party, exactly. The ledger is the account ledger whose printed name matches an
    # active related-party fact. Both sides come from both engines (§7 ledgers; table related_party_flows).
    named = sorted(f["value"]["v"] for f in facts if f["kind"] == "related_party" and f["status"] == "active")
    ledgers = sorted(set(LEDGERS) & doc_types)
    by_file = {x["file_id"]: x for x in payload.get("ledgers", [])}
    related_ledgers = [r for r in (related_ledgers or []) if r["file_id"] in by_file]
    for r in sorted(related_ledgers, key=lambda x: x["file_id"]):
        led = by_file[r["file_id"]]
        for p in fiscal_years:
            flow = next((x for x in tables.get("related_party_flows", {}).get(p, []) if x["key"] == r["party_key"]),
                        None)
            if p not in led["periods"]:
                # Owner decision B (2026-10-20): block only when the bank shows money with the party that year (either
                # side, so equal money in and out still blocks); with none, nothing is there to reconcile.
                result, detail = x12_uncovered_year(flow)
                add("X-12", p, "block", result, party=r["party"], ledger_file=r["file_id"], **detail)
                if result == "fail":
                    out[-1]["question"] = gap_question(
                        "X-12", f"xtest:X-12@{p}:{r['file_id']}",
                        "The bank shows money with the related party in a year its ledger does not cover. What "
                        "should happen?")
                continue
            lp = led["periods"][p]
            change = D(lp["credits"]) - D(lp["debits"])
            row = next((x for x in tables.get("related_party_flows", {}).get(p, []) if x["key"] == r["party_key"]), None)
            bank_net = (D(row["money_in"] or "0") - D(row["money_out"] or "0")) if row else ZERO
            add("X-12", p, "block", "pass" if change == bank_net else "fail", party=r["party"],
                ledger_file=r["file_id"], ledger_change=change, bank_net=bank_net, difference=change - bank_net)
    for p in ([] if related_ledgers else fiscal_years):
        rp_in, rp_out = _v(metrics, "related_party_in", p), _v(metrics, "related_party_out", p)
        net = _v(metrics, "related_party_net", p)
        if not named and not rp_in and not rp_out:
            add("X-12", p, "block", "not_measurable", related_party_net=net,
                reason="no related party in the fact file and no related-party money")
        else:
            add("X-12", p, "block", "not_measurable", related_party_net=net,
                reason="the related party's ledger is not in the files")

    # BANK-TWIN (owner decision D, 2026-10-20): see bank_twin_rows.
    for row in bank_twin_rows(payload.get("bank_files", []), bank_sources or [], fiscal_years):
        q = row.pop("question", None)
        add("BANK-TWIN", row["period"], "block", row["result"], **row["detail"])
        if q:
            out[-1]["question"] = q

    # X-13 (owner decision 2026-10-22: "ledger debits"): the packing-credit ledger is the client's own book, so every
    # payment to it from the bank (repayments, and interest paid to it) is a debit on it. For each packing-credit
    # ledger (an account ledger a person classed `packing_credit_loan`, A1) and each fiscal year it covers, the bank's
    # money out to the ledger's party equals the ledger's debits, exactly; a difference blocks with its amount and raises
    # decision A3's question (K1). Both sides come from both engines (§7 ledgers; table party_bank_flows). The pack's
    # own rule stays: money routed via a packing-credit account with no packing-credit ledger in the files blocks.
    via_pc = sorted(f["fact_id"] for f in facts if f["kind"] == "routing" and f["status"] == "active"
                    and f["value"].get("v") == VIA_PC)
    pc = [r for r in (pc_ledgers or []) if r["file_id"] in by_file]
    for r in sorted(pc, key=lambda x: x["file_id"]):
        led = by_file[r["file_id"]]
        for p in fiscal_years:
            if p not in led["periods"]:
                add("X-13", p, "block", "not_measurable", ledger_file=r["file_id"],
                    reason="the packing-credit ledger does not cover this year")
                continue
            debits = D(led["periods"][p]["debits"])
            row = next((x for x in tables.get("party_bank_flows", {}).get(p, [])
                        if r["party_key"] is not None and x["key"] == r["party_key"]), None)
            bank_out = D(row["money_out"] or "0") if row else ZERO
            add("X-13", p, "block", "pass" if bank_out == debits else "fail", ledger_file=r["file_id"],
                ledger_debits=debits, bank_money_out=bank_out, difference=debits - bank_out,
                bank_names_the_ledger="yes" if r["party_key"] is not None else "no")
            if bank_out != debits:
                out[-1]["question"] = gap_question(
                    "X-13", f"xtest:X-13@{p}:{r['file_id']}",
                    "The bank's payments to the packing-credit account and that account's own ledger disagree for "
                    "this year. What should happen?")
    if not pc and via_pc:
        add("X-13", "ALL", "block", "fail", routing_facts=via_pc,
            reason="money is routed through the packing-credit account, but no packing-credit ledger is in the files")
    elif not pc:
        add("X-13", "ALL", "block", "not_measurable",
            reason="no packing-credit ledger is in the files and no fact says money is routed through one")

    # X-17: the composition scan ran at step 7; every hit became a question there
    for h in step7_x17:
        add("X-17", "ALL", "question", "question", record_id=h["record_id"], term=h["term"],
            question_id=h.get("question_id"), review_status=h.get("review_status"))
    if ratio_bases:                                         # X-20: no ratio printed on a bad base
        out += x20_rows(metrics, fiscal_years, ratio_bases)
    return out
