"""Multiples, peer medians and the value they imply. Pure math, like engine.py."""

from dataclasses import dataclass

from numpy import percentile

US_TAX = .21  # one rate for everyone, so return on capital compares businesses, not tax bills

MULTIPLES = [("ev_sales", "EV / Sales"), ("ev_ebitda", "EV / EBITDA"), ("pe", "P / E"),
             ("forward_pe", "Forward P / E"), ("fcf_yield", "FCF yield")]
QUALITY = [("growth", "Revenue growth"), ("gross_margin", "Gross margin"),
           ("operating_margin", "Operating margin"), ("return_on_capital", "Return on capital")]


BOOK_MULTIPLES = [("pe", "P / E"), ("forward_pe", "Forward P / E"), ("price_to_book", "Price / book")]
BOOK_QUALITY = [("growth", "Revenue growth"), ("return_on_equity", "Return on equity"),
                ("equity_to_assets", "Equity / assets")]


def columns(book):
    """The multiples and quality figures that fit this kind of company."""
    return (BOOK_MULTIPLES, BOOK_QUALITY) if book else (MULTIPLES, QUALITY)


@dataclass
class PeerInput:
    """What gets typed in for one company."""
    ticker: str
    price: float | None = None
    forward_eps: float | None = None
    adjust_revenue: float = 0.0     # $ millions, added to the filed figure
    adjust_ebitda: float = 0.0
    adjust_net_income: float = 0.0
    reason: str = ""                # why it belongs, and where the typed numbers came from
    split: float = 1.0              # shares today for each share on its newest filing


@dataclass
class Comps:
    subject: tuple      # (Comparable, PeerInput, measures)
    peers: list         # the same, one per peer
    quartiles: dict     # quartiles[multiple] -> (25th, median, 75th) or None
    implied: dict       # implied[multiple] -> (low, middle, high) value per share


def _ratio(top, bottom):
    return top / bottom if top is not None and bottom is not None and bottom > 0 else None


def net_debt(company):
    b = {line: value.amount for line, value in company.balances.items()}
    return (b["short_term_debt"] + b["long_term_debt"] + b["minority_interest"]
            - b["cash"] - b["short_term_investments"] - b["long_term_investments"])


def _bases(company, inputs):
    """What each multiple is a multiple of, in $ millions."""
    ltm = company.ltm
    return {"ev_sales": ltm("revenue") + inputs.adjust_revenue,
            "ev_ebitda": ltm("operating_income") + ltm("da") + inputs.adjust_ebitda,
            "pe": ltm("net_income") + inputs.adjust_net_income,
            "fcf_yield": ltm("operating_cash_flow") + ltm("capex") - ltm("stock_comp")}


def measure(company, inputs):
    """Every multiple and quality figure for one company. None means not meaningful."""
    ltm, base = company.ltm, _bases(company, inputs)
    cap = inputs.price * company.shares * inputs.split if inputs.price else None
    equity = company.balances["equity"].amount
    ev = cap + net_debt(company) if cap else None
    positive = lambda multiple: multiple if multiple is not None and multiple > 0 else None
    return {
        "market_cap": cap,
        "enterprise_value": ev,
        "ev_sales": positive(_ratio(ev, base["ev_sales"])),
        "ev_ebitda": positive(_ratio(ev, base["ev_ebitda"])),
        "pe": _ratio(cap, base["pe"]),
        "forward_pe": _ratio(inputs.price or None, inputs.forward_eps),
        "fcf_yield": positive(_ratio(base["fcf_yield"], cap)),
        "growth": company.growth,
        "price_to_book": _ratio(cap, equity),
        "gross_margin": 1 - ltm("cost_of_sales") / ltm("revenue"),
        "operating_margin": ltm("operating_income") / ltm("revenue"),
        "return_on_equity": _ratio(base["pe"], equity),
        "equity_to_assets": _ratio(equity, company.balances["total_assets"].amount),
        "return_on_capital": _ratio(ltm("operating_income") * (1 - US_TAX),
                                    net_debt(company) + equity),
    }


def _value_per_share(multiple, rate, company, inputs):
    if multiple == "forward_pe":
        return rate * inputs.forward_eps if inputs.forward_eps and inputs.forward_eps > 0 else None
    shares = company.shares * inputs.split
    if multiple == "price_to_book":
        equity = company.balances["equity"].amount
        return rate * equity / shares if equity > 0 else None
    base = _bases(company, inputs)[multiple]
    if base <= 0:
        return None
    if multiple == "pe":
        return rate * base / shares
    if multiple == "fcf_yield":
        return base / rate / shares
    return (rate * base - net_debt(company)) / shares


def compare(subject, peers):
    """subject and peers are (Comparable, PeerInput) pairs."""
    measured = [(company, inputs, measure(company, inputs)) for company, inputs in peers]
    quartiles, implied = {}, {}
    for multiple, _ in columns(subject[0].book)[0]:
        rates = [m[multiple] for _, _, m in measured if m[multiple] is not None]
        quartiles[multiple] = tuple(float(q) for q in percentile(rates, (25, 50, 75))) if rates else None
        if rates:
            values = [_value_per_share(multiple, rate, *subject) for rate in quartiles[multiple]]
            if None not in values:
                implied[multiple] = tuple(sorted(values))
    return Comps((*subject, measure(*subject)), measured, quartiles, implied)


def exit_multiple(projection, valuation):
    """The EV / EBITDA the DCF assumes a buyer pays at the end of year five."""
    last = projection.years[-1]
    ending = (valuation.terminal_share * valuation.enterprise_value
              * (1 + valuation.wacc) ** len(projection.years))
    return ending / (projection.lines["operating_income"][last] + projection.lines["da"][last])
