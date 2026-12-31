import random
from datetime import date

import pytest

from filing_model import book_value as B
from filing_model.data import ModelError
from filing_model.valuation import MarketInputs
from tests.helpers import make_history

BANK = dict(net_income=120, equity=1000, total_assets=12000, dividends=-40, buybacks=-20, diluted_shares=100,
            basic_shares=99, revenue=500)
MARKET = MarketInputs(.05, 1.0, .05, .055, 0, .03, 12, 100)


def flat(roe=.12, payout=.5, terminal=.12):
    return B.BookAssumptions([roe] * 5, [payout] * 5, terminal)


def test_year_one_by_hand():
    p = B.project(make_history(**BANK), flat())
    # 1,000 x 12% = 120 earned, 60 paid out, 60 kept
    assert (p.lines["net_income"][2026], p.lines["paid_out"][2026], p.lines["equity"][2026]) == (120, 60, 1060)


def test_earning_exactly_the_cost_of_equity_is_worth_book_value():
    h, a = make_history(**BANK), flat(.10, .5, .10)
    v = B.value(B.project(h, a), h, a, MARKET, date(2025, 12, 31))
    assert v.per_share == pytest.approx(10)


def test_steady_growth_matches_the_textbook_formula():
    # price / book = (ROE - g) / (ke - g) when the payout is exactly 1 - g / ROE
    h, a = make_history(**BANK), flat(.12, 1 - .03 / .12, .12)
    v = B.value(B.project(h, a), h, a, MARKET, date(2025, 12, 31))
    assert v.per_share == pytest.approx(10 * (.12 - .03) / (.10 - .03))


def test_book_value_and_dividends_always_agree():
    rng = random.Random(3)
    h = make_history(**BANK)
    for _ in range(300):
        a = B.BookAssumptions([rng.uniform(.02, .4) for _ in range(5)], [rng.uniform(0, 1.2) for _ in range(5)],
                              rng.uniform(.04, .3))
        v = B.value(B.project(h, a), h, a, MARKET, date(2026, 6, 30))
        assert v.per_share == pytest.approx(v.dividend_per_share)


def test_negative_book_value_gets_one_sentence():
    with pytest.raises(ModelError, match="negative book value"):
        B.project(make_history(**{**BANK, "equity": -5}), flat())
