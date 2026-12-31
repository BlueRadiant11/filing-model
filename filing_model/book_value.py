"""The model for banks and insurers, and for any company whose filing doesn't show operating income.

Debt is a bank's raw material, not its financing, so free cash flow means little. Instead:

    value = book value today + the profit it earns above its cost of equity, discounted

The same assumptions also give a dividend discount value. The two must agree, and that is the check.
Pure math: no network, no files, no interface.
"""

from dataclasses import dataclass, field
from datetime import date

from filing_model.data import ModelError
from filing_model.engine import LONG_RUN_GROWTH
from filing_model.valuation import GRID_STEPS, Grid, cost_of_equity

HORIZON = 5
LINES = ("revenue", "net_income", "total_assets", "equity", "dividends", "buybacks", "stock_issued")
MAX_DEFAULT_ROE = .60   # above this, buybacks have shrunk book value too far for ROE to mean much


@dataclass
class BookAssumptions:
    roe: list            # net income / equity at the start of the year
    payout: list         # dividends plus net buybacks / net income
    terminal_roe: float
    reasons: dict = field(default_factory=dict)


@dataclass
class BookProjection:
    years: list
    opening_year: int
    lines: dict          # lines[line][year]


@dataclass
class BookValuation:
    cost_of_equity: float
    equity_value: float  # today
    per_share: float
    dividend_per_share: float   # the same value from dividends alone; must match
    terminal_share: float
    upside: float | None
    grid: Grid           # waccs holds the cost of equity


def income(history, year):
    """Net income that belongs to common shareholders. Preferred dividends come out first if they were filed."""
    common = history.lines.get("common_income", {}).get(year)
    whole = _at(history, "net_income", year)
    return common.amount if common and abs(common.amount - whole) < .3 * abs(whole) else whole


def _at(history, line, year):
    value = history.lines[line].get(year)
    return value.amount if value else 0.0


def missing(history):
    year = history.years[-1]
    return [line for line in ("net_income", "equity", "diluted_shares") if year not in history.lines[line]]


def check_usable(history):
    lost = missing(history)
    if lost:
        raise ModelError(f"{history.name}'s 10-K doesn't give a clear figure for "
                         f"{', '.join(l.replace('_', ' ') for l in lost)}, so it can't be valued.")
    if _at(history, "equity", history.years[-1]) <= 0:
        raise ModelError(f"{history.name} has negative book value, so a model built on book value can't value it.")


def past_roe(history, year):
    """On opening equity, like the forecast. The first year on file has no opening figure, so it uses its own."""
    start = _at(history, "equity", year - 1) or _at(history, "equity", year)
    return income(history, year) / start if start > 0 else None


def past_payout(history, year):
    earned = income(history, year)
    paid = -(_at(history, "dividends", year) + _at(history, "buybacks", year) + _at(history, "stock_issued", year))
    return paid / earned if earned > 0 else None


def default_assumptions(history, terminal_growth=LONG_RUN_GROWTH):
    """The average of the reported years, repeated. A starting point, not a view."""
    returns = [r for r in (past_roe(history, y) for y in history.years[-3:]) if r is not None]
    payouts = [p for p in (past_payout(history, y) for y in history.years[-3:]) if p is not None]
    roe = min(MAX_DEFAULT_ROE, max(0.0, sum(returns) / len(returns))) if returns else 0.0
    # Growth is what's left after payouts, so keep it from running past ten percent a year or shrinking.
    payout = sum(payouts) / len(payouts) if payouts else 0.0
    payout = min(1.0, max(payout, 1 - .10 / roe if roe > .10 else 0.0))
    return BookAssumptions([roe] * HORIZON, [payout] * HORIZON, max(roe, terminal_growth))


def project(history, a):
    check_usable(history)
    year = history.years[-1]
    lines = {"equity": {year: _at(history, "equity", year)}, "net_income": {}, "paid_out": {}, "charge": {}}
    years = [year + n for n in range(1, HORIZON + 1)]
    for i, y in enumerate(years):
        opening = lines["equity"][y - 1]
        lines["net_income"][y] = opening * a.roe[i]
        lines["paid_out"][y] = max(0.0, lines["net_income"][y]) * a.payout[i]
        lines["equity"][y] = opening + lines["net_income"][y] - lines["paid_out"][y]
        if lines["equity"][y] <= 0:
            raise ModelError(f"Book value runs out in FY{y}. Raise return on equity or lower the payout.")
    return BookProjection(years, year, lines)


def value(projection, history, a, market, today):
    p, n = projection, len(projection.years)
    book = p.lines["equity"][p.opening_year]
    elapsed = (today - date.fromisoformat(history.fiscal_year_ends[p.opening_year])).days / 365
    ending = p.lines["equity"][p.years[-1]]

    def worth(rate, growth):
        if growth >= rate:
            raise ModelError(f"Set terminal growth ({growth:.1%}) below the cost of equity ({rate:.1%}).")
        excess = sum((p.lines["net_income"][y] - rate * p.lines["equity"][y - 1]) / (1 + rate) ** i
                     for i, y in enumerate(p.years, start=1))
        later = ending * (a.terminal_roe - rate) / (rate - growth) / (1 + rate) ** n
        paid = sum(p.lines["paid_out"][y] / (1 + rate) ** i for i, y in enumerate(p.years, start=1))
        final = ending * (a.terminal_roe - growth) / (rate - growth) / (1 + rate) ** n
        roll = (1 + rate) ** elapsed
        return (book + excess + later) * roll, (paid + final) * roll, final * roll

    rate, growth = cost_of_equity(market), market.terminal_growth
    equity, dividends, final = worth(rate, growth)
    rates, growths = [rate + s for s in GRID_STEPS], [growth + s for s in GRID_STEPS]
    grid = [[worth(r, g)[0] / market.shares if g < r else None for g in growths] for r in rates]
    per_share = equity / market.shares
    return BookValuation(rate, equity, per_share, dividends / market.shares, final / dividends if dividends else 0.0,
                         per_share / market.share_price - 1 if market.share_price else None,
                         Grid(rates, growths, grid))
