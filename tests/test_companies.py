"""Real 10-Ks that broke the reader. Expected figures were read off each filing."""

import json
from datetime import date
from pathlib import Path

import pytest

from filing_model import book_value
from filing_model.data import build_history, check_subtotals
from filing_model.engine import default_assumptions, project
from filing_model.valuation import default_market, value

RAW = json.loads((Path(__file__).parent / "fixtures" / "companies.json").read_text())


def newest(ticker, line):
    history = build_history(RAW[ticker])
    return history.lines[line][history.years[-1]].amount


# Filings whose tagged data leaves something out. The reader says so instead of hiding it.
INCOMPLETE = {"spg": "Total assets", "noc": "Operating income"}


@pytest.mark.parametrize("ticker", [t for t in RAW if t not in INCOMPLETE])
def test_loads_with_nothing_missing_and_every_section_adding_up(ticker):
    history = build_history(RAW[ticker])
    assert history.gaps == []
    assert history.book or check_subtotals(history) == []


@pytest.mark.parametrize("ticker, line, amount", [
    ("amzn", "total_liabilities", 406977),          # no such line filed: 818,042 less 411,065
    ("amzn", "other_noncurrent_liabilities", 123324),  # leases 87,339 and other 35,985
    ("amzn", "tax", 19087),                         # printed as a negative
    ("amzn", "after_tax_items", -554),
    ("amzn", "ppe", 357025),
    ("amzn", "fx_on_cash", 1164),
    ("abt", "net_interest", -185),                  # printed as expense 493 less income 308
    ("abt", "da", 3116),                            # 1,434 and 1,682
    ("wmt", "revenue", 713163),                     # includes membership income
    ("wmt", "short_term_debt", 10994),              # 6,596 and 3,542 and finance leases 856
    ("wmt", "minority_interest", 6563),             # 6,270 and redeemable 293
    ("tsla", "long_term_debt", 6736),               # Tesla's own tag
    ("tsla", "ppe", 40643),
    ("bsx", "long_term_debt", 11137),
    ("bsx", "equity", 24233),
    ("insp", "tax", -80),                           # a real tax benefit stays negative
    ("podd", "tax", 92),
    ("msft", "da", 38534),
    ("msft", "capex", -115948),                     # investing comes after financing here
    ("ko", "net_interest", -868),                   # expense 1,654 printed as a positive
    ("hd", "change_in_cash", -270),                 # printed before 99 of FX
    ("xom", "operating_income", None),              # not filed, so it's worked out
    ("exc", "long_term_debt", 47803),               # the page data shows a subsidiary's 11,022
    ("ccl", "da", 2790),
    ("cvs", "da", 4606),                            # from the reconciliation under a direct cash flow
    ("noc", "cost_of_sales", 33641),
    ("noc", "sga", 4033),
    ("orcl", "long_term_debt", 122342),
    ("vtr", "long_term_debt", 13011),               # Ventas's own tag
    ("aep", "ppe", 92374),
    ("dvn", "cash", 1434),
    ("ceg", "operating_income", 3086),              # no addition tree in the filing at all
    ("bkng", "equity", -5578),
    ("jnj", "revenue", 94193),
    ("unp", "operating_income", 9846),
    ("jpm", "net_income", 57048),
    ("jpm", "equity", 342393),                      # 362,438 less 20,045 of preferred
    ("pgr", "net_income", 11308),
    ("mcd", "diluted_shares", 716.4),               # filed in millions, not single shares
    ("cost", "working_capital_change", 2320),       # payables rose 2,755; the data has it negative
])
def test_figures_match_the_filing(ticker, line, amount):
    if amount is None:
        history = build_history(RAW[ticker])
        assert "Worked out" in history.lines[line][history.years[-1]].label
    else:
        assert newest(ticker, line) == pytest.approx(amount, abs=1)


def test_a_corrected_sign_is_labeled():
    history = build_history(RAW["cost"])
    assert "sign corrected" in history.lines["working_capital_change"][2026].label


@pytest.mark.parametrize("ticker", INCOMPLETE)
def test_an_incomplete_filing_is_reported_and_still_balances(ticker):
    history = build_history(RAW[ticker])
    assert any(INCOMPLETE[ticker] in p for p in check_subtotals(history))
    p = project(history, default_assumptions(history))
    assert all(abs(gap) < 1e-6 for gaps in p.checks.values() for gap in gaps)


@pytest.mark.parametrize("ticker", RAW)
def test_every_company_runs_to_a_value(ticker):
    history = build_history(RAW[ticker])
    market, _ = default_market(history, {"price": 100.0, "beta": 1.0, "risk_free": .045})
    if history.book:
        a = book_value.default_assumptions(history)
        v = book_value.value(book_value.project(history, a), history, a, market, date(2026, 12, 30))
        assert v.per_share == pytest.approx(v.dividend_per_share)
    else:
        a = default_assumptions(history)
        p = project(history, a)
        assert all(abs(gap) < 1e-6 for gaps in p.checks.values() for gap in gaps)
        value(p, history, a, market, date(2026, 12, 30))


def test_banks_and_insurers_use_book_value_and_nobody_else_does():
    assert {t for t in RAW if build_history(RAW[t]).book} == {"jpm", "pgr", "gs"}
