"""Share price, beta and the ten-year Treasury yield. Yahoo's chart feed is free but unofficial, so anything
it can't give comes back as None and can be typed instead. Only tickers are ever sent."""

import json
import urllib.parse
import urllib.request
from datetime import date
from functools import lru_cache

MIN_MONTHS = 24  # fewer monthly returns than this say little about beta


@lru_cache(maxsize=2048)
def _chart(symbol, span, step):
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(symbol)}?range={span}&interval={step}&events=split"
    try:
        request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(request, timeout=8) as reply:
            return json.load(reply)["chart"]["result"][0]
    except Exception:
        return None


def clear():
    _chart.cache_clear()


def _price(chart):
    meta = (chart or {}).get("meta", {})
    return round(float(meta["regularMarketPrice"]), 2) if meta.get("currency") == "USD" and meta.get("regularMarketPrice") else None


def latest(ticker):
    return _price(_chart(ticker, "1d", "1d"))


def risk_free():
    """The ten-year Treasury yield, or None."""
    chart = _chart("^TNX", "1d", "1d")
    level = (chart or {}).get("meta", {}).get("regularMarketPrice")
    return round(level / 100, 4) if level and 0 < level < 20 else None


def _monthly(chart):
    """{month: return}, with dividends reinvested."""
    try:
        closes = chart["indicators"]["adjclose"][0]["adjclose"]
        months = [(stamp // 86400 + 15) // 30.4375 for stamp in chart["timestamp"]]
    except (KeyError, TypeError, IndexError):
        return {}
    pairs = [(m, c) for m, c in zip(months, closes) if c]
    return {m: now / before - 1 for (_, before), (m, now) in zip(pairs, pairs[1:])}


def beta_from(stock, market):
    """Slope of the stock's monthly returns on the market's, moved a third of the way to 1, as Bloomberg does."""
    shared = sorted(set(stock) & set(market))
    if len(shared) < MIN_MONTHS:
        return None
    x, y = [market[m] for m in shared], [stock[m] for m in shared]
    mean_x, mean_y = sum(x) / len(x), sum(y) / len(y)
    spread = sum((a - mean_x) ** 2 for a in x)
    slope = sum((a - mean_x) * (b - mean_y) for a, b in zip(x, y)) / spread if spread else 1.0
    return round(min(2.5, max(.3, slope * 2 / 3 + 1 / 3)), 2)


def split_factor(ticker, since):
    """How many shares one share filed on this date has become since. since is an ISO date."""
    events = ((_chart(ticker, "5y", "1mo") or {}).get("events") or {}).get("splits") or {}
    factor = 1.0
    for event in events.values():
        if date.fromtimestamp(event["date"]).isoformat() > since and event.get("denominator"):
            factor *= event["numerator"] / event["denominator"]
    return factor


def market(ticker, since=None):
    """{'price', 'beta', 'risk_free', 'split'}. since is when the shares were counted. The rest are None if the feed doesn't have them."""
    stock = _chart(ticker, "5y", "1mo")
    return {"price": _price(stock) or latest(ticker), "risk_free": risk_free(),
            "split": split_factor(ticker, since) if since else 1.0,
            "beta": beta_from(_monthly(stock), _monthly(_chart("SPY", "5y", "1mo")))}
