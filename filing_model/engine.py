"""Project the three statements. Pure math: no network, no files, no interface.

Costs are positive numbers that get subtracted. In the cash flow, money going out is negative.
"""

import re
from dataclasses import dataclass, field
from statistics import median

from filing_model.data import ModelError, needed_gaps

HORIZON = 5
DAYS = 365
LONG_RUN_GROWTH = .025       # where default growth ends up, and the default terminal growth
US_TAX = .21
GROWTH_LIMITS = (-.10, .30)  # a merger or a spin-off can make past growth meaningless


@dataclass
class PendingSale:
    """A business being sold, assumed to leave on the first day of close_year."""
    revenue: float
    operating_profit: float
    da: float
    proceeds_after_tax: float
    close_year: int


@dataclass
class Assumptions:
    # One value per projected year.
    growth: list
    cost_of_sales_pct: list      # this and the next six are shares of revenue
    rnd_pct: list
    sga_pct: list
    other_operating_pct: list
    da_pct: list
    stock_comp_pct: list
    capex_pct: list
    tax_rate: list
    receivable_days: list        # on revenue
    inventory_days: list         # on cost of sales
    payable_days: list           # on cost of sales
    dividends: list              # $ millions, positive
    buybacks: list               # $ millions, positive
    net_borrowing: list          # $ millions, negative to repay
    # One value for the whole forecast.
    interest_rate: float
    cash_yield: float
    sale: PendingSale | None = None
    reasons: dict = field(default_factory=dict)


@dataclass
class Projection:
    years: list
    opening_year: int
    lines: dict      # lines[line][year]; balance-sheet lines include the opening year
    checks: dict     # checks[year] -> (balance gap, cash gap)
    warnings: list


COSTS = ("cost_of_sales", "rnd", "sga", "other_operating")
# Held at the last reported figure.
FLAT = ("short_term_investments", "long_term_investments", "other_current_assets", "goodwill", "other_noncurrent_assets",
        "minority_interest",
        "other_current_liabilities", "other_noncurrent_liabilities")
ASSETS = ("cash", "short_term_investments", "receivables", "inventory", "held_for_sale_assets",
          "other_current_assets", "long_term_investments", "fixed_assets", "goodwill", "other_noncurrent_assets")
LIABILITIES = ("payables", "debt", "held_for_sale_liabilities", "minority_interest", "other_current_liabilities",
               "other_noncurrent_liabilities")


def opening_balance(history):
    """The last reported balance sheet, grouped the way the model projects it."""
    year = history.years[-1]
    at = lambda line: history.lines[line][year].amount
    opening = {line: at(line) for line in ("cash", "receivables", "inventory", "held_for_sale_assets",
                                           "payables", "held_for_sale_liabilities", "equity", *FLAT)}
    opening["fixed_assets"] = at("ppe") + at("intangibles")
    opening["debt"] = at("short_term_debt") + at("long_term_debt")
    return opening


def _fade(start, end):
    """Five values, moving from start in year one to end in year five in equal steps."""
    return [start + (end - start) * i / (HORIZON - 1) for i in range(HORIZON)]


def _past_growth(history):
    """Average yearly growth over the last three years, or as many as were filed."""
    have = [y for y in history.years[-4:] if y in history.lines["revenue"]]
    first, last = (history.lines["revenue"][y].amount for y in (have[0], have[-1]))
    if len(have) < 2 or first <= 0 or last <= 0:
        return LONG_RUN_GROWTH
    low, high = GROWTH_LIMITS
    return min(high, max(low, (last / first) ** (1 / (have[-1] - have[0])) - 1))


ONE_OFF_NAMES = (r"impairment|restructuring|write-?(down|off)|(gains?|loss(es)?)\)? *(\(\w+\) )?(on|from) .*(sale|dispos|divest)"
                 r"|gain on|merger|acquisition-related|litigation|separation costs")


def _usual_other_costs(history):
    """Other operating costs hold write-downs, restructuring and gains on sales. Leave out the ones the filing
    names, take the middle of the last three years for the rest, and never assume a gain repeats."""
    def recurring(year):
        value = history.lines["other_operating"][year]
        return value.amount - sum(a for label, a in value.components if re.search(ONE_OFF_NAMES, label, re.I))
    shares = [recurring(y) / history.lines["revenue"][y].amount
              for y in history.years[-3:] if y in history.lines["other_operating"]
              and y in history.lines["revenue"] and history.lines["revenue"][y].amount > 0]
    return max(0.0, median(shares)) if shares else 0.0


def default_assumptions(history, sale=None):
    """Last year's figures repeated, with four exceptions so the forecast can settle down: growth fades
    toward the long run, capex and D&A move to a level that supports that growth, one-off costs and gains
    are smoothed, and an unusual tax rate goes back to 21%. A starting point, not a view."""
    year = history.years[-1]
    at = lambda line: history.lines[line][year].amount
    revenue, da, cost_scale = at("revenue"), at("da"), 1.0
    if sale:
        # The 10-K doesn't split the sold business's costs, so shrink every cost line alike.
        revenue -= sale.revenue
        da -= sale.da
        costs = sum(at(line) for line in COSTS)
        cost_scale = (revenue - (at("operating_income") - sale.operating_profit)) / costs
    share = lambda amount: [amount / revenue] * HORIZON
    tax_rate = at("tax") / at("pretax_income") if at("pretax_income") > 0 else US_TAX
    if not .10 <= tax_rate <= .35:
        tax_rate = US_TAX
    # Assets grow with sales, so capex has to cover D&A plus that growth, and no more.
    growth = _fade(_past_growth(history), LONG_RUN_GROWTH)
    last_capex, da_pct = max(0.0, -at("capex") / at("revenue")), max(0.0, da / revenue)
    assets = (at("ppe") + at("intangibles")) / revenue
    needed = [g / (1 + g) * assets for g in growth]
    if last_capex >= da_pct + needed[-1]:
        da_path = [da_pct] * HORIZON
        capex_path = [min(last_capex, max(0.0, da_pct + n)) for n in needed]
    else:  # D&A is mostly on businesses bought in the past, and it runs off
        da_path, capex_path = _fade(da_pct, max(0.0, last_capex - needed[-1])), [last_capex] * HORIZON
    cost_of_sales = at("cost_of_sales") * cost_scale
    # Held-for-sale items already left these balances, so measure them on the remaining business.
    per_day = lambda balance, flow: [balance / flow * DAYS if flow else 0.0] * HORIZON
    a = Assumptions(
        growth=growth,
        cost_of_sales_pct=share(cost_of_sales),
        rnd_pct=share(at("rnd") * cost_scale),
        sga_pct=share(at("sga") * cost_scale),
        other_operating_pct=[_usual_other_costs(history) * at("revenue") * cost_scale / revenue] * HORIZON,
        da_pct=da_path,
        stock_comp_pct=[at("stock_comp") / at("revenue")] * HORIZON,
        capex_pct=capex_path,
        tax_rate=[tax_rate] * HORIZON,
        receivable_days=per_day(at("receivables"), revenue),
        inventory_days=per_day(at("inventory"), cost_of_sales),
        payable_days=per_day(at("payables"), cost_of_sales),
        dividends=[-at("dividends")] * HORIZON,
        buybacks=[-at("buybacks")] * HORIZON,
        net_borrowing=[0.0] * HORIZON,
        # Placeholders: a 10-K reports only the net of the two.
        interest_rate=0.045,
        cash_yield=0.04,
        sale=sale,
    )
    if not needed_gaps(history):
        _keep_cash(history, a, year)
    return a


def _keep_cash(history, a, year):
    """Where last year's payouts would empty the bank account, buy back less stock first, then borrow.
    Neither changes the DCF, which values the cash the business makes before anyone is paid."""
    for i in range(HORIZON):
        lines = project(history, a).lines
        floor = min(lines["cash"][year], .02 * history.lines["revenue"][year].amount)
        short = floor - lines["cash"][year + 1 + i]
        if short > 0:
            cut = min(short, max(0.0, a.buybacks[i]))
            a.buybacks[i] -= cut
            a.net_borrowing[i] += short - cut


def balance_gap(lines, year):
    """Assets minus liabilities and equity, from the individual lines."""
    return (sum(lines[line][year] for line in ASSETS)
            - sum(lines[line][year] for line in LIABILITIES) - lines["equity"][year])


def _project_year(prior, revenue_before, i, year, a):
    sale = a.sale if a.sale and a.sale.close_year == year else None
    y = {}

    # Income statement
    y["revenue"] = (revenue_before - (sale.revenue if sale else 0)) * (1 + a.growth[i])
    for line in COSTS:
        y[line] = y["revenue"] * getattr(a, line + "_pct")[i]
    y["gross_profit"] = y["revenue"] - y["cost_of_sales"]
    y["operating_income"] = y["gross_profit"] - y["rnd"] - y["sga"] - y["other_operating"]
    y["net_interest"] = ((prior["cash"] + prior["short_term_investments"] + prior["long_term_investments"]) * a.cash_yield
                         - prior["debt"] * a.interest_rate)
    y["pretax_income"] = y["operating_income"] + y["net_interest"]
    y["tax"] = max(0.0, y["pretax_income"]) * a.tax_rate[i]
    y["net_income"] = y["pretax_income"] - y["tax"]

    # Working capital
    y["receivables"] = y["revenue"] * a.receivable_days[i] / DAYS
    y["inventory"] = y["cost_of_sales"] * a.inventory_days[i] / DAYS
    y["payables"] = y["cost_of_sales"] * a.payable_days[i] / DAYS
    y["working_capital_change"] = -((y["receivables"] - prior["receivables"])
                                    + (y["inventory"] - prior["inventory"])
                                    - (y["payables"] - prior["payables"]))

    # Sale of a business: held-for-sale items leave, cash arrives, the difference is a gain
    for line in ("held_for_sale_assets", "held_for_sale_liabilities"):
        y[line] = 0.0 if sale else prior[line]
    y["sale_proceeds"] = sale.proceeds_after_tax if sale else 0.0
    y["sale_gain"] = (y["sale_proceeds"] - (prior["held_for_sale_assets"]
                                            - prior["held_for_sale_liabilities"])) if sale else 0.0

    # Cash flow
    y["capex"] = -y["revenue"] * a.capex_pct[i]
    # Assets can't be written down below zero.
    y["da"] = min(y["revenue"] * a.da_pct[i], prior["fixed_assets"] - y["capex"])
    y["stock_comp"] = y["revenue"] * a.stock_comp_pct[i]
    y["operating_cash_flow"] = (y["net_income"] + y["da"] + y["stock_comp"]
                                + y["working_capital_change"])
    y["investing_cash_flow"] = y["capex"] + y["sale_proceeds"]
    y["net_borrowing"] = a.net_borrowing[i]
    y["dividends"] = -a.dividends[i]
    y["buybacks"] = -a.buybacks[i]
    y["financing_cash_flow"] = y["net_borrowing"] + y["dividends"] + y["buybacks"]
    y["change_in_cash"] = (y["operating_cash_flow"] + y["investing_cash_flow"]
                           + y["financing_cash_flow"])

    # Rest of the balance sheet. Cash comes only from the cash flow, never from forcing a balance.
    y["cash"] = prior["cash"] + y["change_in_cash"]
    y["fixed_assets"] = prior["fixed_assets"] - y["capex"] - y["da"]
    y["debt"] = prior["debt"] + y["net_borrowing"]
    y["equity"] = (prior["equity"] + y["net_income"] + y["stock_comp"] + y["dividends"]
                   + y["buybacks"] + y["sale_gain"])
    for line in FLAT:
        y[line] = prior[line]
    return y


def project(history, assumptions):
    year = history.years[-1]
    missing = sorted({line for line, _ in needed_gaps(history)})
    if missing:
        raise ModelError(f"Fill in FY{year} first: {', '.join(m.replace('_', ' ') for m in missing)}.")

    opening = opening_balance(history)
    lines = {line: {year: amount} for line, amount in opening.items()}
    years, checks, warnings = [], {}, []
    prior, revenue = opening, history.lines["revenue"][year].amount
    for i in range(HORIZON):
        year += 1
        now = _project_year(prior, revenue, i, year, assumptions)
        wanted = now["revenue"] * assumptions.da_pct[i]
        if now["da"] < wanted - .001:
            warnings.append(f"FY{year}: D&A is held to {now['da']:,.0f} instead of {wanted:,.0f}, because PP&E and "
                            "intangibles would run out. Raise capex or lower D&A.")
        if now["cash"] < 0:
            warnings.append(f"FY{year}: cash runs out ({now['cash']:,.0f}). Borrow more or pay out less.")
        for line, amount in now.items():
            lines.setdefault(line, {})[year] = amount
        years.append(year)
        prior, revenue = now, now["revenue"]

    for y in [history.years[-1], *years]:
        lines.setdefault("total_assets", {})[y] = sum(lines[line][y] for line in ASSETS)
        lines.setdefault("total_liabilities_and_equity", {})[y] = (
            sum(lines[line][y] for line in LIABILITIES) + lines["equity"][y])
    for y in years:
        flows = sum(lines[f][y] for f in ("operating_cash_flow", "investing_cash_flow",
                                          "financing_cash_flow"))
        checks[y] = (balance_gap(lines, y), lines["cash"][y] - lines["cash"][y - 1] - flows)
    return Projection(years, history.years[-1], lines, checks, warnings)
