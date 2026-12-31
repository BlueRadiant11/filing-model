import json
import random
from pathlib import Path

import pytest

from filing_model.data import ModelError, build_history
from filing_model.engine import PendingSale, balance_gap, default_assumptions, project
from tests.helpers import SMALL, make_history

RMD = build_history(json.loads((Path(__file__).parent / "fixtures" / "rmd.json").read_text()))


def small_assumptions(**changes):
    a = default_assumptions(make_history(**SMALL))
    inputs = dict(growth=.10, cost_of_sales_pct=.40, rnd_pct=.05, sga_pct=.20, other_operating_pct=.05,
                  da_pct=.04, stock_comp_pct=.01, capex_pct=.05, tax_rate=.25, receivable_days=36.5,
                  inventory_days=73, payable_days=36.5, dividends=20, buybacks=30, net_borrowing=0)
    for name, value in {**inputs, **changes}.items():
        if name in inputs:
            setattr(a, name, [value] * 5)
        else:
            setattr(a, name, value)
    if "interest_rate" not in changes:
        a.interest_rate, a.cash_yield = .05, .02
    return a


# Worked by hand:
#   revenue 1000 x 1.10 = 1100; costs 440 + 55 + 220 + 55 = 770; operating income 330
#   interest = 100 x 2% - 200 x 5% = -8; pre-tax 322; tax 80.5; net income 241.5
#   receivables 1100 x 36.5/365 = 110; inventory 440 x 73/365 = 88; payables 440 x 36.5/365 = 44
#   working capital uses 10 + 8 - 4 = 14
#   operating cash = 241.5 + 44 + 11 - 14 = 282.5; investing -55; financing -20 - 30 = -50
#   cash 100 + 177.5 = 277.5; fixed assets 300 + 55 - 44 = 311
#   equity 500 + 241.5 + 11 - 50 = 702.5; assets = 1006.5 = liabilities 304 + 702.5
BY_HAND = dict(
    revenue=1100, cost_of_sales=440, gross_profit=660, rnd=55, sga=220, other_operating=55,
    operating_income=330, net_interest=-8, pretax_income=322, tax=80.5, net_income=241.5,
    da=44, stock_comp=11, working_capital_change=-14, operating_cash_flow=282.5, capex=-55,
    investing_cash_flow=-55, financing_cash_flow=-50, change_in_cash=177.5,
    cash=277.5, receivables=110, inventory=88, fixed_assets=311, total_assets=1006.5,
    payables=44, debt=200, equity=702.5, total_liabilities_and_equity=1006.5,
)


@pytest.mark.parametrize("line", BY_HAND)
def test_year_one_matches_the_hand_calculation(line):
    p = project(make_history(**SMALL), small_assumptions())
    assert p.lines[line][2026] == pytest.approx(BY_HAND[line], abs=1e-9)


def test_year_two_opens_from_year_one():
    p = project(make_history(**SMALL), small_assumptions())
    assert p.years == [2026, 2027, 2028, 2029, 2030]
    assert p.lines["net_interest"][2027] == pytest.approx(277.5 * .02 - 200 * .05)


def test_always_balances_across_500_random_cases():
    rng = random.Random(7)
    history = make_history(**{**SMALL, "held_for_sale_assets": 70, "held_for_sale_liabilities": 10,
                              "total_current_assets": 380, "total_assets": 870, "equity": 560,
                              "total_current_liabilities": 125, "total_liabilities": 310})
    for case in range(500):
        a = small_assumptions()
        for name in ("cost_of_sales_pct", "rnd_pct", "sga_pct", "tax_rate"):
            setattr(a, name, [rng.uniform(0, .4) for _ in range(5)])
        a.growth = [rng.uniform(-.2, .4) for _ in range(5)]
        a.capex_pct = [rng.uniform(.04, .15) for _ in range(5)]
        a.receivable_days = [rng.uniform(5, 120) for _ in range(5)]
        a.net_borrowing = [rng.uniform(-20, 100) for _ in range(5)]
        a.buybacks = [rng.uniform(0, 200) for _ in range(5)]
        if case % 2:
            a.sale = PendingSale(100, 20, 5, rng.uniform(20, 150), rng.choice([2026, 2027, 2028]))
        for year, (balance, cash) in project(history, a).checks.items():
            assert abs(balance) < .001 and abs(cash) < .001, (case, year)


@pytest.mark.parametrize("line", ["cash", "receivables", "fixed_assets", "debt", "equity"])
def test_the_balance_check_can_fail(line):
    p = project(make_history(**SMALL), small_assumptions())
    p.lines[line][2027] += 5
    assert abs(balance_gap(p.lines, 2027)) == pytest.approx(5)


def test_a_loss_pays_no_tax():
    p = project(make_history(**SMALL), small_assumptions(sga_pct=.60))
    assert p.lines["pretax_income"][2026] < 0
    assert p.lines["tax"][2026] == 0


def test_depreciation_stops_when_fixed_assets_run_out():
    p = project(make_history(**SMALL), small_assumptions(da_pct=.20, capex_pct=.05))
    assert any("FY2027" in w for w in p.warnings)
    assert all(p.lines["fixed_assets"][y] >= -1e-9 for y in p.years)
    assert all(gap == pytest.approx((0, 0), abs=1e-9) for gap in p.checks.values())


def test_negative_cash_is_a_warning():
    p = project(make_history(**SMALL), small_assumptions(buybacks=600))
    assert any("FY2026" in w and "cash" in w.lower() for w in p.warnings)


def test_pending_sale():
    history = make_history(**{**SMALL, "held_for_sale_assets": 70, "held_for_sale_liabilities": 10,
                              "total_current_assets": 380, "total_assets": 870, "equity": 560,
                              "total_current_liabilities": 125, "total_liabilities": 310})
    before = project(history, small_assumptions())
    after = project(history, small_assumptions(sale=PendingSale(100, 20, 5, 90, 2026)))
    assert before.lines["held_for_sale_assets"][2030] == 70
    assert after.lines["revenue"][2026] == pytest.approx((1000 - 100) * 1.1)
    assert after.lines["held_for_sale_assets"][2026] == 0
    assert after.lines["held_for_sale_liabilities"][2026] == 0
    assert after.lines["sale_proceeds"][2026] == 90
    assert after.lines["sale_gain"][2026] == 30
    assert after.lines["operating_income"][2026] == pytest.approx(990 * .30)
    assert after.checks[2026] == pytest.approx((0, 0), abs=1e-9)
    assert after.lines["sale_proceeds"][2027] == 0


def usual_costs():
    """Last year's operating costs, except that restructuring is dropped and amortization is its middle share of sales."""
    at = lambda line, year=2026: RMD.lines[line][year].amount
    amortization = sorted(a / at("revenue", y) for y, a in ((2024, 46.521), (2025, 45.273), (2026, 45.466)))[1]
    return at("cost_of_sales") + at("rnd") + at("sga") + amortization * at("revenue")


def test_defaults_start_from_last_year_and_fade():
    a = default_assumptions(RMD)
    p = project(RMD, a)
    last = RMD.lines
    three = (last["revenue"][2026].amount / last["revenue"][2023].amount) ** (1 / 3) - 1
    assert a.growth[0] < three + 1e-6 and a.growth[-1] == pytest.approx(.025)
    assert a.growth == sorted(a.growth, reverse=True)
    # Last year's margin, without the restructuring charge.
    assert p.lines["operating_income"][2027] / p.lines["revenue"][2027] == pytest.approx(
        1 - usual_costs() / last["revenue"][2026].amount, abs=1e-6)
    assert all(abs(b) < .001 and abs(c) < .001 for b, c in p.checks.values())


def test_defaults_with_a_sale_describe_the_remaining_business():
    sale = PendingSale(220, 28, 28, 457, 2027)
    a = default_assumptions(RMD, sale)
    p = project(RMD, a)
    costs = sum(RMD.lines[c][2026].amount for c in ("cost_of_sales", "rnd", "sga", "other_operating"))
    scale = (5653.443 - 220 - (1886.715 - 28)) / costs
    remaining = 1 - usual_costs() * scale / (5653.443 - 220)
    assert p.lines["operating_income"][2027] / p.lines["revenue"][2027] == pytest.approx(remaining, abs=1e-6)
    assert a.da_pct[0] == pytest.approx((RMD.lines["da"][2026].amount - 28) / (5653.443 - 220))


def test_gaps_must_be_filled_first():
    history = make_history(**SMALL)
    history.gaps.append(("inventory", 2025))
    with pytest.raises(ModelError, match="inventory"):
        project(history, small_assumptions())


def test_sale_defaults_measure_days_on_the_remaining_business():
    """Held-for-sale receivables already left the receivables line, so flat growth needs no new cash."""
    a = default_assumptions(RMD, PendingSale(220, 28, 28, 416, 2027))
    a.growth = [0.0] * 5
    assert project(RMD, a).lines["working_capital_change"][2027] == pytest.approx(0, abs=1e-6)


def test_minority_interests_stay_on_the_balance_sheet():
    history = make_history(**{**SMALL, "minority_interest": 60, "equity": 440})
    p = project(history, small_assumptions())
    assert p.lines["minority_interest"][2030] == 60
    assert p.checks[2030] == pytest.approx((0, 0), abs=1e-9)


def test_a_one_off_cost_or_tax_rate_is_not_repeated():
    history = make_history(**{**SMALL, "tax": 2})
    assert default_assumptions(history).tax_rate[0] == pytest.approx(.21)


def test_growth_defaults_are_limited():
    from filing_model.data import Value
    history = make_history(year=2025, **SMALL)
    history.years = [2024, 2025]
    for by_year in history.lines.values():
        by_year[2024] = by_year[2025]
    history.lines["revenue"][2024] = Value(100.0, "revenue", "2024-12-31", "a", "u")
    assert max(default_assumptions(history).growth) <= .30


def test_defaults_cut_buybacks_then_borrow_before_cash_runs_out():
    history = make_history(**{**SMALL, "buybacks": -900, "dividends": -400})
    a = default_assumptions(history)
    p = project(history, a)
    assert min(p.lines["cash"].values()) > 0 and not p.warnings
    assert a.buybacks[0] < 900 and sum(a.net_borrowing) > 0
    assert all(gap == pytest.approx((0, 0), abs=1e-6) for gap in p.checks.values())
