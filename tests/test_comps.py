import json
from datetime import date
from pathlib import Path

import pytest

from filing_model import peers, store
from filing_model.comps import PeerInput, compare, exit_multiple, measure
from filing_model.data import ModelError, Value, build_history, current_shares
from filing_model.engine import default_assumptions, project
from filing_model.export import export
from filing_model.peers import BALANCES, FLOWS, Comparable
from filing_model.valuation import MarketInputs, value
from tests.test_export import recalculate

RAW = json.loads((Path(__file__).parent / "fixtures" / "peers.json").read_text())
REAL = {t.upper(): peers.build(r) for t, r in RAW.items()}


def company(ticker="AAA", shares=10, **amounts):
    v = lambda a: Value(float(a), "x", "2026-09-30", "a", "https://www.sec.gov/x")
    base = dict(revenue=1000, cost_of_sales=400, operating_income=200, da=50, stock_comp=10, net_income=150,
                operating_cash_flow=220, capex=-60, cash=100, short_term_investments=50, short_term_debt=20,
                long_term_debt=180, minority_interest=0, equity=750,
                long_term_investments=0, total_assets=1100)
    base.update(amounts)
    return Comparable(ticker, ticker, "2026-09-30", {f: [v(base[f]), v(0), v(0)] for f in FLOWS},
                      [v(base["revenue"] / 1.1), v(0), v(0)], {b: v(base[b]) for b in BALANCES}, shares, 0.0, [])


def test_twelve_months_from_the_filings():
    rmd = REAL["RMD"]
    assert rmd.as_of == "2026-09-30"
    assert rmd.ltm("revenue") == pytest.approx(5653.443 + 1414.814 - 1335.582, abs=.01)
    assert rmd.ltm("operating_income") == pytest.approx(1886.715 + 453.0 - 446.5, abs=.2)
    assert rmd.cover_shares == pytest.approx(140.657, abs=.001)
    assert rmd.balances["cash"].amount == pytest.approx(1010.742, abs=.001)


def test_year_to_date_is_used_not_the_quarter():
    # Stryker's third quarter alone was 6,520; nine months were 19,129.
    assert REAL["SYK"].flows["revenue"][1].amount == 19129


def test_multiples_by_hand():
    m = measure(company(), PeerInput("AAA", price=250, forward_eps=20))
    # value 2,500 + debt 200 - cash 150 = 2,550; EBITDA 250
    assert m["enterprise_value"] == 2550
    assert m["ev_sales"] == pytest.approx(2.55)
    assert m["ev_ebitda"] == pytest.approx(10.2)
    assert m["pe"] == pytest.approx(2500 / 150)
    assert m["forward_pe"] == pytest.approx(12.5)
    assert m["fcf_yield"] == pytest.approx((220 - 60 - 10) / 2500)
    assert m["growth"] == pytest.approx(.10)
    assert m["gross_margin"] == pytest.approx(.60)
    assert m["return_on_capital"] == pytest.approx(200 * .79 / (200 + 750 - 150))


def test_adjustments_change_only_what_they_name():
    m = measure(company(), PeerInput("AAA", price=250, adjust_revenue=-100, adjust_ebitda=50, adjust_net_income=-50))
    assert m["ev_sales"] == pytest.approx(2550 / 900)
    assert m["ev_ebitda"] == pytest.approx(2550 / 300)
    assert m["pe"] == pytest.approx(25)


def test_losses_and_missing_prices_are_not_meaningful():
    m = measure(company(net_income=-5, operating_income=-90), PeerInput("AAA", price=250))
    assert m["pe"] is None and m["ev_ebitda"] is None and m["forward_pe"] is None
    assert measure(company(), PeerInput("AAA"))["ev_sales"] is None


def peer_set():
    rows = [(company(f"P{i}"), PeerInput(f"P{i}", price=p, forward_eps=20)) for i, p in enumerate((150, 250, 350))]
    return compare((company("SUB"), PeerInput("SUB", price=200, forward_eps=16)), rows)


def test_implied_value_by_hand():
    c = peer_set()
    low, middle, high = c.implied["ev_ebitda"]
    # peers trade at 6.2, 10.2 and 14.2 times; quartiles 8.2 and 12.2; EBITDA 250, net debt 50, 10 shares
    assert c.quartiles["ev_ebitda"] == pytest.approx((8.2, 10.2, 12.2))
    assert (low, middle, high) == pytest.approx((200, 250, 300))
    assert c.implied["forward_pe"][1] == pytest.approx(12.5 * 16)
    # a higher yield means a lower value, so low still comes first
    assert c.implied["fcf_yield"] == tuple(sorted(c.implied["fcf_yield"]))


def test_exit_multiple_by_hand():
    from tests.helpers import SMALL, make_history
    from tests.test_engine import small_assumptions
    h, a = make_history(**SMALL), small_assumptions()
    m = MarketInputs(.04, 1.2, .05, .05, 0, .03, 300, 10)
    p = project(h, a)
    v = value(p, h, a, m, date(2025, 12, 31))
    ending = v.free_cash_flow[2030] * 1.03 / (.10 - .03)
    assert exit_multiple(p, v) == pytest.approx(ending / (p.lines["operating_income"][2030] + p.lines["da"][2030]))


def test_inputs_are_saved(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "FOLDER", tmp_path)
    assert store.load_comps("RMD") is None
    subject = PeerInput("RMD", adjust_revenue=-202, reason="MatrixCare")
    rows = [PeerInput("SYK", price=293.52, reason="Large medtech")]
    store.save_comps("RMD", subject, rows, date(2026, 12, 30))
    assert store.load_comps("RMD") == (subject, rows, date(2026, 12, 30))


@pytest.fixture(scope="module")
def workbook(tmp_path_factory):
    history = build_history(json.loads((Path(__file__).parent / "fixtures" / "rmd.json").read_text()))
    a, m = default_assumptions(history), MarketInputs(.0507, 1.0, .045, .055, .02, .03, 238.0, current_shares(history))
    subject = (REAL["RMD"], PeerInput("RMD", price=238.0, forward_eps=12, adjust_revenue=-202, adjust_ebitda=-51))
    rows = [(REAL["SYK"], PeerInput("SYK", 293.52, 15)), (REAL["DXCM"], PeerInput("DXCM", 81.24)),
            (REAL["MDT"], PeerInput("MDT", 92.82, 6)), (REAL["INSP"], PeerInput("INSP", 54.63, -1))]
    comps = compare(subject, rows)
    path = tmp_path_factory.mktemp("x") / "comps.xlsx"
    cells = export(history, a, m, date(2026, 12, 30), path, comps, date(2026, 12, 30))
    p = project(history, a)
    return comps, cells, recalculate(path), exit_multiple(p, value(p, history, a, m, date(2026, 12, 30))), path


def test_workbook_matches_the_app(workbook):
    comps, cells, at, multiple, _ = workbook
    for company, inputs, measures in [comps.subject, *comps.peers]:
        for name, amount in measures.items():
            if ("comps", company.ticker, name) not in cells:
                assert name in ("price_to_book", "return_on_equity", "equity_to_assets")  # shown for banks only
                continue
            got = at("Comps", cells["comps", company.ticker, name])
            if amount is None:
                assert got == "n/m", (company.ticker, name)
            else:
                assert got == pytest.approx(amount), (company.ticker, name)
    for name, values in comps.implied.items():
        for i, amount in enumerate(values):
            assert at("Comps", cells["implied", name, i]) == pytest.approx(amount, abs=.01), name
    assert at("Comps", cells["exit_multiple"]) == pytest.approx(multiple)


def test_workbook_shows_the_filing_pieces(workbook):
    from openpyxl import load_workbook
    _, cells, at, _, path = workbook
    ref = cells["peer", "RMD", "revenue"]
    assert at("Peers", ref) == pytest.approx(5732.675, abs=.01)
    sheet = load_workbook(path)["Peers"]
    assert str(sheet[ref].value).startswith("=")
    assert sheet["C" + ref[1:]].hyperlink.target.startswith("https://www.sec.gov/")


def test_missing_line_names_the_company():
    raw = json.loads(json.dumps(RAW["syk"]))
    for key in ("annual", "quarter", "year_ago"):
        raw[key]["statements"]["cash_flow"] = []
    with pytest.raises(ModelError, match="SYK"):
        peers.build(raw)


def bank_comps():
    rows = [(REAL["BAC"], PeerInput("BAC", 45.0, 4.5)), (REAL["WFC"], PeerInput("WFC", 80.0))]
    return compare((REAL["JPM"], PeerInput("JPM", 300.0, 21)), rows)


def test_banks_are_compared_on_earnings_and_book_value():
    c = bank_comps()
    assert set(c.implied) == {"pe", "forward_pe", "price_to_book"}
    jpm, inputs, m = c.subject
    equity = jpm.balances["equity"].amount
    assert m["price_to_book"] == pytest.approx(300 * jpm.shares / equity)
    assert m["return_on_equity"] == pytest.approx(jpm.ltm("net_income") / equity)
    assert c.implied["price_to_book"][1] == pytest.approx(c.quartiles["price_to_book"][1] * equity / jpm.shares)


def test_a_later_split_changes_the_share_count():
    before, after = (measure(company(), PeerInput("AAA", price=p, split=s)) for p, s in ((250, 1), (10, 25)))
    assert before["pe"] == pytest.approx(after["pe"])


def test_bank_workbook_matches_the_app(tmp_path):
    from filing_model import book_value
    from filing_model.export import export_book
    from filing_model.valuation import default_market
    history = build_history(json.loads((Path(__file__).parent / "fixtures" / "companies.json").read_text())["jpm"])
    a = book_value.default_assumptions(history)
    a.roe, a.payout = [.16, .155, .15, .145, .14], [.6, .62, .64, .66, .68]
    market, _ = default_market(history, {"price": 300.0, "beta": 1.1, "risk_free": .05})
    today, c = date(2026, 12, 30), bank_comps()
    v = book_value.value(book_value.project(history, a), history, a, market, today)
    cells = export_book(history, a, market, today, tmp_path / "x.xlsx", c, today)
    at = recalculate(tmp_path / "x.xlsx")
    assert at("Valuation", cells["per_share"]) == pytest.approx(v.per_share, abs=.01)
    assert at("Valuation", cells["dividend_per_share"]) == pytest.approx(v.dividend_per_share, abs=.01)
    assert at("Checks", cells["status"]) == "PASS"
    for i in range(5):
        for j in range(5):
            assert at("Valuation", cells["grid", i, j]) == pytest.approx(v.grid.per_share[i][j], abs=.01)
    for company_, _, measures in [c.subject, *c.peers]:
        for name in ("pe", "price_to_book", "return_on_equity", "equity_to_assets", "growth"):
            assert at("Comps", cells["comps", company_.ticker, name]) == pytest.approx(measures[name]), name
    for name, values in c.implied.items():
        for i, amount in enumerate(values):
            assert at("Comps", cells["implied", name, i]) == pytest.approx(amount, abs=.01), name


def test_a_filing_with_extra_quarters_still_finds_the_year_before():
    raw = json.loads(json.dumps(RAW["syk"]))
    end = max(d for r in raw["annual"]["statements"]["income"] for d in r["values"])
    raw["annual"]["statements"]["income"][0]["values"][f"{end[:4]}-09-30"] = 1.0  # Simon Property prints quarters too
    assert peers.build(raw).prior_revenue[0].amount == REAL["SYK"].prior_revenue[0].amount
