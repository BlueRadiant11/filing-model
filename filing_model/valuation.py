"""Discounted cash flow. Pure math, like engine.py."""

from dataclasses import dataclass
from datetime import date

from filing_model.data import ModelError, current_shares
from filing_model.engine import LONG_RUN_GROWTH

GRID_STEPS = (-.01, -.005, 0, .005, .01)


@dataclass
class MarketInputs:
    risk_free: float
    beta: float
    equity_premium: float
    cost_of_debt: float          # before tax
    debt_weight: float           # target share of debt in the capital structure
    terminal_growth: float
    share_price: float | None
    shares: float                # diluted, millions
    split: float = 1.0           # shares today for each share on the newest 10-K


@dataclass
class Grid:
    waccs: list
    growths: list
    per_share: list              # per_share[wacc][growth]; None where growth >= WACC


@dataclass
class Valuation:
    wacc: float
    free_cash_flow: dict
    enterprise_value: float      # at the last fiscal year end
    equity_value: float          # today
    per_share: float
    terminal_share: float        # how much of enterprise value is the terminal value
    upside: float | None
    grid: Grid


DEBT_SPREAD = .0125


def default_market(history, quote):
    """(starting inputs, where the looked-up ones came from). quote is what prices.market() returned."""
    year = history.years[-1]
    at = lambda line: history.lines[line][year].amount if year in history.lines[line] else 0.0
    risk_free, beta, price = quote.get("risk_free"), quote.get("beta"), quote.get("price")
    split = quote.get("split") or 1.0
    shares = current_shares(history) * split
    debt = at("short_term_debt") + at("long_term_debt")
    weight = round(debt / (debt + price * shares), 3) if price and not history.book and debt > 0 else 0.0
    sources = {}
    if risk_free:
        sources["risk_free"] = "Ten-year US Treasury yield, from Yahoo Finance."
    if beta:
        sources["beta"] = ("Five years of monthly returns against the S&P 500 (SPY), from Yahoo Finance, moved a "
                           "third of the way toward 1.")
    if weight:
        sources["debt_weight"] = "Debt on the balance sheet against today's market value."
    risk_free = risk_free or .045
    return MarketInputs(risk_free, beta or 1.0, .045, round(risk_free + DEBT_SPREAD, 4), weight,
                        LONG_RUN_GROWTH, price, shares, split), sources


def cost_of_equity(market):
    return market.risk_free + market.beta * market.equity_premium


def wacc(market, assumptions):
    after_tax_debt = market.cost_of_debt * (1 - assumptions.tax_rate[-1])
    return (1 - market.debt_weight) * cost_of_equity(market) + market.debt_weight * after_tax_debt


def free_cash_flow(projection, assumptions):
    """Cash available to all investors. Stock compensation is not added back: it is a real cost."""
    lines = projection.lines
    return {year: lines["operating_income"][year] * (1 - assumptions.tax_rate[i])
            + lines["da"][year] + lines["capex"][year] + lines["working_capital_change"][year]
            for i, year in enumerate(projection.years)}


def _enterprise_value(flows, rate, growth):
    """Year-end discounting. Returns (total, terminal part)."""
    if growth >= rate:
        raise ModelError(f"Set terminal growth ({growth:.1%}) below the discount rate ({rate:.1%}).")
    present = sum(flow / (1 + rate) ** n for n, flow in enumerate(flows, start=1))
    terminal = flows[-1] * (1 + growth) / (rate - growth) / (1 + rate) ** len(flows)
    return present + terminal, terminal


def value(projection, history, assumptions, market, today):
    year = history.years[-1]
    at = lambda line: history.lines[line][year].amount
    flows = free_cash_flow(projection, assumptions)
    ordered = [flows[y] for y in projection.years]
    # Minority interests come off too: that share of the business belongs to someone else.
    net_cash = (at("cash") + at("short_term_investments") + at("long_term_investments") - at("short_term_debt")
                - at("long_term_debt") - at("minority_interest"))
    elapsed = (today - date.fromisoformat(history.fiscal_year_ends[year])).days / 365
    roll_forward = (1 + cost_of_equity(market)) ** elapsed
    sale = assumptions.sale

    def equity_today(rate, growth):
        enterprise, terminal = _enterprise_value(ordered, rate, growth)
        # The sale closes on the first day of its year, so year one is not discounted.
        proceeds = (sale.proceeds_after_tax / (1 + rate) ** (sale.close_year - projection.years[0])
                    if sale else 0)
        return (enterprise + net_cash + proceeds) * roll_forward, enterprise, terminal

    rate, growth = wacc(market, assumptions), market.terminal_growth
    equity, enterprise, terminal = equity_today(rate, growth)
    waccs = [rate + step for step in GRID_STEPS]
    growths = [growth + step for step in GRID_STEPS]
    table = [[equity_today(w, g)[0] / market.shares if g < w else None for g in growths] for w in waccs]
    per_share = equity / market.shares
    return Valuation(rate, flows, enterprise, equity, per_share, terminal / enterprise,
                     per_share / market.share_price - 1 if market.share_price else None,
                     Grid(waccs, growths, table))
