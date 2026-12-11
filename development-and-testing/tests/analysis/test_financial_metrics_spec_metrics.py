"""Task 2 on the full draft registry: every metric it works out from other metrics, checked against hand
calculations (exact fractions, worked out independently below), plus the rules around them. No database.

The profit-and-loss figures are the synthetic fixture's FY2023 numbers in a US calendar-year model:
sales 1,000, cost of goods 620, operating expenses 250, depreciation 20, interest 20, income tax 25.
"""

from __future__ import annotations

from decimal import Decimal
from fractions import Fraction

import pytest

from pg.analysis import financial_metrics as fm
from tests.analysis.model_builder import base_doc, derived, proven

SYNTHETIC = fm.ClientForm("US", 1, True)
REAL = fm.ClientForm("US", 1, False)
P = "FY2022"


@pytest.fixture(scope="module")
def defs() -> fm.Definitions:
    return fm.load_definitions()


def money(x) -> str:
    return f"{Decimal(x):.6f}"


def frac(x: Fraction) -> str:
    """The oracle's rounding: 10 places, half-even, written out independently of the engine."""
    scaled = x * 10 ** 10
    whole, rest = divmod(scaled.numerator, scaled.denominator)
    if 2 * rest > scaled.denominator or (2 * rest == scaled.denominator and whole % 2):
        whole += 1
    sign = "-" if whole < 0 else ""
    whole = abs(whole)
    return f"{sign}{whole // 10 ** 10}.{whole % 10 ** 10:010d}"


SALES, COGS, OPEX, DA, INTEREST, TAX = 1000, 620, 250, 20, 20, 25
GP = SALES - COGS                      # 380
EBITDA = GP - OPEX                     # 130
EBIT = EBITDA - DA                     # 110
PAT = EBIT - INTEREST - TAX            # 65 (also the P&L's net result: nothing else is in this P&L)
PBT = PAT + TAX                        # 90

# What each approved formula reads (owner 2026-11-24).
READS = {"gross_profit": ["pl_income", "cogs"], "profit_before_tax": ["pl_net_result", "income_tax"],
         "ebit": ["profit_before_tax", "interest_expense"], "ebitda": ["ebit", "depreciation_amortisation"],
         "pat": ["pl_net_result"], "gross_margin_pct": ["gross_profit", "pl_income"],
         "cogs_pct_of_revenue": ["cogs", "pl_income"], "ebitda_margin_pct": ["ebitda", "pl_income"],
         "ebit_margin_pct": ["ebit", "pl_income"], "pat_margin_pct": ["pat", "pl_income"]}


def pl_doc(sales=SALES, cogs=COGS, opex=OPEX, da=DA, interest=INTEREST, tax=TAX, held=True):
    gp, ebitda = sales - cogs, sales - cogs - opex
    ebit = ebitda - da
    pat = ebit - interest - tax
    extra = [proven("cogs", P, money(cogs)), proven("operating_expenses", P, money(opex)),
             proven("depreciation_amortisation", P, money(da)), proven("interest_expense", P, money(interest)),
             proven("income_tax", P, money(tax)),
             proven("pl_income", P, money(sales)), proven("pl_net_result", P, money(pat))]
    if held:                           # step 8 writes every figure into the locked model (rule N12)
        extra += [derived("gross_profit", P, money(gp), ["pl_income", "cogs"], "money"),
                  derived("ebitda", P, money(ebitda), ["ebit", "depreciation_amortisation"], "money"),
                  derived("profit_before_tax", P, money(pat + tax), ["pl_net_result", "income_tax"], "money"),
                  derived("ebit", P, money(ebit), ["profit_before_tax", "interest_expense"], "money"),
                  derived("pat", P, money(pat), ["pl_net_result"], "money")]
        for mid, num in (("gross_margin_pct", gp), ("cogs_pct_of_revenue", cogs), ("ebitda_margin_pct", ebitda),
                         ("ebit_margin_pct", ebit), ("pat_margin_pct", pat)):
            if sales > 0:
                extra.append(derived(mid, P, frac(Fraction(num, sales)), ["pl_income"]))
    return base_doc(revenue={"FY2021": "900.000000", P: money(sales), "FY2023": "1100.000000"},
                    extra_metrics=tuple(extra))


def one(d, defs, metric_id, form=SYNTHETIC, outside=False, period=P) -> fm.MetricResult:
    (r,) = fm.calculate(d, defs, form, [metric_id], [period], outside_model=outside)
    return r


ORACLE = {
    "gross_profit": money(GP),
    "ebitda": money(EBITDA),
    "ebit": money(EBIT),
    "profit_before_tax": money(PBT),
    "pat": money(PAT),
    "gross_margin_pct": frac(Fraction(GP, SALES)),               # 0.38
    "cogs_pct_of_revenue": frac(Fraction(COGS, SALES)),          # 0.62
    "ebitda_margin_pct": frac(Fraction(EBITDA, SALES)),          # 0.13
    "ebit_margin_pct": frac(Fraction(EBIT, SALES)),              # 0.11
    "pat_margin_pct": frac(Fraction(PAT, SALES)),                # 0.065
}


@pytest.mark.parametrize("metric_id", sorted(ORACLE))
def test_the_pl_ladder_matches_the_hand_calculation(defs, metric_id):
    r = one(pl_doc(), defs, metric_id)
    assert (r.calculation_status, r.reason_code, r.value) == ("calculated", "OK", ORACLE[metric_id])
    assert [i.metric_id for i in r.inputs] == READS[metric_id]


def test_ebit_includes_other_income_wherever_the_pl_prints_it(defs):
    """Owner 2026-11-24, answer (a): with 40 of other income the net result is 105 (65 + 40), so EBIT is 150."""
    d = pl_doc(held=False)
    next(m for m in d["metrics"] if m["id"] == "pl_net_result")["value"] = money(PAT + 40)
    d["metrics"] += [derived("profit_before_tax", P, money(PBT + 40), ["pl_net_result", "income_tax"], "money"),
                     derived("ebit", P, money(EBIT + 40), ["profit_before_tax", "interest_expense"], "money")]
    assert one(d, defs, "profit_before_tax").value == money(PBT + 40)
    assert one(d, defs, "ebit").value == money(150)


def test_sales_register_sales_never_enter_a_pl_margin(defs):
    d = pl_doc()
    next(m for m in d["metrics"] if m["id"] == "revenue_invoiced" and m["period"] == P)["value"] = money(2000)
    assert one(d, defs, "gross_margin_pct").value == ORACLE["gross_margin_pct"]


def test_the_oracle_numbers_are_the_fixtures():
    assert ORACLE["gross_margin_pct"] == "0.3800000000" and ORACLE["pat_margin_pct"] == "0.0650000000"
    assert (ORACLE["gross_profit"], ORACLE["ebitda"], ORACLE["ebit"], ORACLE["pat"]) == (
        "380.000000", "130.000000", "110.000000", "65.000000")


def test_displays_come_from_the_formatter(defs):
    assert one(pl_doc(), defs, "gross_margin_pct").display_text == "+38.0%"
    assert one(pl_doc(), defs, "cogs_pct_of_revenue").display_text == "62.0%"
    assert one(pl_doc(), defs, "pat_margin_pct").display_text == "+6.5%"
    assert one(pl_doc(), defs, "ebitda").display_text == "$130"


@pytest.mark.parametrize("metric_id", ["gross_profit", "ebitda", "ebit", "pat"])
def test_not_in_the_model_is_unavailable_unless_the_owner_allows_computing(defs, metric_id):
    d = pl_doc(held=False)
    assert one(d, defs, metric_id).reason_code in ("NOT_IN_MODEL", "INPUT_MISSING")
    if metric_id == "gross_profit":                  # its inputs are model values, so it can be computed
        r = one(d, defs, metric_id, outside=True)
        assert (r.calculation_status, r.value, r.review_flags) == ("calculated", money(GP),
                                                                    ("COMPUTED_OUTSIDE_MODEL",))


def test_a_model_value_that_disagrees_with_its_formula_is_a_mismatch_never_corrected(defs):
    d = pl_doc()
    next(m for m in d["metrics"] if m["id"] == "ebitda")["value"] = "131.000000"
    r = one(d, defs, "ebitda")
    assert (r.calculation_status, r.reason_code, r.value) == ("mismatch", "MODEL_VALUE_DIFFERS", None)


def test_a_loss_making_year_gives_negative_margins_not_a_refusal(defs):
    d = pl_doc(opex=500)                             # EBITDA −120, EBIT −140, PAT −185
    assert one(d, defs, "pat").value == money(-185)
    assert one(d, defs, "pat_margin_pct").value == frac(Fraction(-185, SALES))
    assert one(d, defs, "ebit_margin_pct").display_text == "−14.0%"


@pytest.mark.parametrize("metric_id", ["gross_margin_pct", "cogs_pct_of_revenue", "ebitda_margin_pct",
                                       "ebit_margin_pct", "pat_margin_pct"])
def test_zero_sales_make_every_margin_not_measurable(defs, metric_id):
    r = one(pl_doc(sales=0), defs, metric_id, outside=True)
    assert (r.calculation_status, r.reason_code, r.value) == ("not_applicable", "BASE_ZERO", None)


@pytest.mark.parametrize("metric_id", sorted(ORACLE))
def test_a_real_client_gets_nothing_from_draft_definitions(defs, metric_id):
    assert one(pl_doc(), defs, metric_id, form=REAL).reason_code == "REGISTRY_NOT_APPROVED"


# --- cash metrics written in 04 §10.2 ------------------------------------------------------------------------------

def cash_doc(**over):
    v = dict(money_in=1500, financing_in=300, related_party_in=100, operating_margin=300, interest_cost=40,
             customer_collections=1050, operating_spend=900, raw_material_spend=400, fixed_monthly=50)
    v.update(over)
    extra = [proven(k, P, money(x)) for k, x in v.items()]
    return base_doc(revenue={"FY2021": "900.000000", P: "1000.000000", "FY2023": "1100.000000"},
                    extra_metrics=tuple(extra))


def test_trade_type_receipts(defs):
    r = one(cash_doc(), defs, "trade_type_receipts", outside=True)
    assert (r.calculation_status, r.value) == ("calculated", money(1500 - 300 - 100))


def test_pl_after_interest_and_its_margin(defs):
    d = cash_doc()
    assert one(d, defs, "pl_after_interest", outside=True).value == money(300 - 40)
    d["metrics"].append(derived("pl_after_interest", P, money(260), ["operating_margin", "interest_cost"], "money"))
    r = one(d, defs, "margin_after_interest_pct", outside=True)
    assert (r.calculation_status, r.value) == ("calculated", frac(Fraction(260, 1000)))


def test_interest_cover_and_margin_before_interest(defs):
    d = cash_doc()
    assert one(d, defs, "interest_cover", outside=True).value == frac(Fraction(300, 40))
    assert one(d, defs, "margin_before_interest_pct", outside=True).value == frac(Fraction(300, 1000))


@pytest.mark.parametrize("metric_id", ["operating_margin", "operating_net", "after_interest_invoiced",
                                       "after_interest_cash", "rm_pct_of_sales", "breakeven_margin_pct"])
def test_cash_payments_without_a_declared_tax_basis_are_not_mixed_with_sales(defs, metric_id):
    """04 §10.2 'one tax basis per ratio': bank payments may include GST/sales tax, so they wait for the owner."""
    r = one(cash_doc(), defs, metric_id, outside=True)
    assert (r.calculation_status, r.reason_code) == ("unavailable", "TAX_BASIS_UNDECLARED")


# --- every calculable metric evaluates ----------------------------------------------------------------------------

def _inputs_for(defs, metric_id) -> list[dict]:
    from pg.analysis import metric_formula as mf
    out = []
    for ref in mf.refs(mf.parse(defs.by_id[metric_id].formula)):
        t = defs.by_id[ref.metric_id].type
        value = {"money": "200.000000", "pct": "0.1000000000", "ratio": "2.0000000000"}.get(t, "5")
        for period in ("FY2021", P):
            if ref.metric_id != "revenue_invoiced":
                out.append(proven(ref.metric_id, period, value, t))
    return out


def test_every_calculable_metric_in_the_registry_evaluates(defs):
    calculable = [d.id for d in defs.by_id.values() if d.status in fm.CALCULABLE]
    assert len(calculable) >= 20
    for metric_id in calculable:
        d = base_doc(revenue={"FY2021": "900.000000", P: "1000.000000", "FY2023": "1100.000000"},
                     extra_metrics=tuple(_inputs_for(defs, metric_id)))
        d["metrics"] = [m for m in d["metrics"] if m["id"] != metric_id]   # the builder's own placeholder figures
        r = one(d, defs, metric_id, outside=True)
        assert (r.calculation_status == "calculated"
                or r.reason_code == "TAX_BASIS_UNDECLARED"), (metric_id, r.reason_code, r.explanation)
