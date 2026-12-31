from datetime import date

import pytest

from filing_model.data import ModelError
from filing_model.engine import PendingSale, Projection, project
from filing_model.valuation import MarketInputs, cost_of_equity, free_cash_flow, value, wacc
from tests.helpers import SMALL, make_history
from tests.test_engine import small_assumptions

FYE = date(2025, 12, 31)


def market(**changes):
    return MarketInputs(**{**dict(risk_free=.04, beta=1.2, equity_premium=.05, cost_of_debt=.05,
                                  debt_weight=.10, terminal_growth=.03, share_price=300, shares=10), **changes})


def ten_percent(**changes):
    """All equity, WACC exactly 10%."""
    return market(risk_free=.04, beta=1.2, equity_premium=.05, debt_weight=0, **changes)


def flat_projection(cash_flow=100):
    years = list(range(2026, 2031))
    lines = {name: {y: 0.0 for y in years} for name in
             ("operating_income", "da", "capex", "working_capital_change")}
    lines["operating_income"] = {y: float(cash_flow) for y in years}
    return Projection(years, 2025, lines, {}, [])


def test_wacc_by_hand():
    a = small_assumptions()  # 25% tax
    # equity 4% + 1.2 x 5% = 10%; debt 5% x (1 - 25%) = 3.75%; 90% x 10% + 10% x 3.75% = 9.375%
    assert cost_of_equity(market()) == pytest.approx(.10)
    assert wacc(market(), a) == pytest.approx(.09375)


def test_free_cash_flow_by_hand():
    a = small_assumptions()
    p = project(make_history(**SMALL), a)
    # 330 x 75% + 44 - 55 - 14 = 222.5; stock compensation is not added back
    assert free_cash_flow(p, a)[2026] == pytest.approx(222.5)


def test_flat_perpetuity():
    """100 a year forever at 10% is worth 1,000."""
    a = small_assumptions(tax_rate=0)
    v = value(flat_projection(), make_history(**SMALL), a, ten_percent(terminal_growth=0), FYE)
    assert v.enterprise_value == pytest.approx(1000)
    # less debt 200, plus cash 100, over 10 shares
    assert v.equity_value == pytest.approx(900)
    assert v.per_share == pytest.approx(90)
    # the terminal value is 1000 / 1.1^5 of the 1000
    assert v.terminal_share == pytest.approx(1 / 1.1 ** 5)


def test_growing_perpetuity():
    a = small_assumptions(tax_rate=0)
    v = value(flat_projection(), make_history(**SMALL), a, ten_percent(terminal_growth=.02), FYE)
    first_five = sum(100 / 1.1 ** n for n in range(1, 6))
    assert v.enterprise_value == pytest.approx(first_five + 100 * 1.02 / .08 / 1.1 ** 5)


def test_equity_grows_to_today_at_the_cost_of_equity():
    a, h = small_assumptions(tax_rate=0), make_history(**SMALL)
    v = value(flat_projection(), h, a, ten_percent(terminal_growth=0), date(2026, 12, 31))
    assert v.equity_value == pytest.approx(900 * 1.1)


@pytest.mark.parametrize("growth", [.10, .12])
def test_growth_must_stay_below_wacc(growth):
    with pytest.raises(ModelError, match="terminal growth"):
        value(flat_projection(), make_history(**SMALL), small_assumptions(),
              ten_percent(terminal_growth=growth), FYE)


def test_sale_proceeds_count_once():
    h = make_history(**SMALL)
    without = value(flat_projection(), h, small_assumptions(tax_rate=0), ten_percent(terminal_growth=0), FYE)
    now = small_assumptions(tax_rate=0, sale=PendingSale(100, 20, 5, 90, 2026))
    later = small_assumptions(tax_rate=0, sale=PendingSale(100, 20, 5, 90, 2028))
    inputs = ten_percent(terminal_growth=0)
    assert value(flat_projection(), h, now, inputs, FYE).equity_value - without.equity_value == pytest.approx(90)
    # closes on the first day of 2028, two years after the balance sheet
    assert value(flat_projection(), h, later, inputs, FYE).equity_value - without.equity_value == pytest.approx(90 / 1.21)


def test_sensitivity_table():
    a, h = small_assumptions(), make_history(**SMALL)
    v = value(project(h, a), h, a, market(), FYE)
    assert len(v.grid.waccs) == len(v.grid.growths) == 5
    assert v.grid.per_share[2][2] == pytest.approx(v.per_share)
    column = [row[2] for row in v.grid.per_share]
    assert column == sorted(column, reverse=True)          # higher WACC, lower value
    assert v.grid.per_share[2] == sorted(v.grid.per_share[2])  # higher growth, higher value


def test_impossible_table_cells_are_blank():
    a, h = small_assumptions(), make_history(**SMALL)
    v = value(project(h, a), h, a, ten_percent(terminal_growth=.085), FYE)
    assert v.grid.per_share[0][4] is None  # 9.0% WACC, 9.5% growth


def test_upside_against_price():
    h, a = make_history(**SMALL), small_assumptions(tax_rate=0)
    v = value(flat_projection(), h, a, ten_percent(terminal_growth=0, share_price=60), FYE)
    assert v.upside == pytest.approx(.5)
    assert value(flat_projection(), h, a, ten_percent(terminal_growth=0, share_price=None), FYE).upside is None


def test_minority_interests_come_off_the_value():
    """That share of the business belongs to someone else."""
    a, inputs = small_assumptions(tax_rate=0), ten_percent(terminal_growth=0)
    h = make_history(**{**SMALL, "minority_interest": 60, "equity": 440})
    assert value(flat_projection(), h, a, inputs, FYE).equity_value == pytest.approx(900 - 60)
