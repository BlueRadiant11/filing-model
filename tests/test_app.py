import json
import shutil
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from filing_model import data, prices, store

FIXTURE = Path(__file__).parent / "fixtures" / "rmd.json"
APP = str(Path(__file__).parent.parent / "app.py")


@pytest.fixture
def app(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    cache.mkdir()
    shutil.copy(FIXTURE, cache / "rmd.json")
    monkeypatch.setattr(data, "CACHE", cache)
    monkeypatch.setattr(store, "FOLDER", tmp_path / "assumptions")

    def no_network(*args):
        raise AssertionError("the app went to the network")
    monkeypatch.setattr(data, "fetch_raw", no_network)
    monkeypatch.setattr(prices, "market", lambda ticker, since=None: {"price": 238.0, "beta": .9, "risk_free": .05, "split": 1.0})
    return AppTest.from_file(APP, default_timeout=30).run()


def load(app, ticker="rmd"):
    app.text_input(key="ticker").set_value(ticker).run()
    assert not app.exception
    return app


def metric(app, label):
    return next(m.value for m in app.metric if m.label == label)


def test_resmed_loads_offline(app):
    load(app)
    text = " ".join(m.value for m in app.markdown)
    assert "5,653.4" in text and "https://www.sec.gov/" in text
    assert metric(app, "Value per share").startswith("$")
    assert metric(app, "Model checks") == "Pass"
    assert not app.get("download_button")[0].disabled


def test_changing_an_input_moves_the_value(app):
    load(app)
    before = metric(app, "Value per share")
    app.number_input(key="RMD-terminal_growth").set_value(2.0).run()
    after = metric(app, "Value per share")
    assert float(after.strip("$")) < float(before.strip("$"))


def test_work_is_still_there_next_time(app):
    load(app)
    app.number_input(key="RMD-share_price").set_value(238.32).run()
    app.text_area(key="RMD-reason-growth").set_value("Device demand.").run()
    again = load(AppTest.from_file(APP, default_timeout=30).run())
    assert again.number_input(key="RMD-share_price").value == 238.32
    assert again.text_area(key="RMD-reason-growth").value == "Device demand."


def test_failed_check_names_the_gap_and_blocks_export(app, monkeypatch):
    from filing_model import engine
    real = engine.project

    def broken(history, assumptions):
        p = real(history, assumptions)
        p.checks[2028] = (12.5, 0.0)
        return p
    monkeypatch.setattr(engine, "project", broken)
    load(app)
    assert metric(app, "Model checks") == "Fail"
    assert any("FY2028" in e.value and "12.5" in e.value for e in app.error)
    assert app.get("download_button")[0].disabled


def test_growth_above_wacc_is_one_sentence(app):
    load(app)
    app.number_input(key="RMD-terminal_growth").set_value(15.0).run()
    assert not app.exception
    assert any("terminal growth" in e.value for e in app.error)


def test_blocked_and_unknown_companies(app, monkeypatch):
    monkeypatch.undo()
    load(app, "TMDX")
    assert [e.value for e in app.error] == ["This ticker is blocked."]

    def unknown(ticker, years=5):
        raise data.ModelError(f"Couldn't find {ticker} at the SEC.")
    monkeypatch.setattr(data, "fetch_history", unknown)
    load(app, "NOPEX")
    assert [e.value for e in app.error] == ["Couldn't find NOPEX at the SEC."]
    load(app, "../x")
    assert "ticker" in app.error[0].value


def test_a_gap_asks_for_the_number_and_the_page(app, monkeypatch):
    real = data.build_history

    def gap(raw, years=5):
        history = real(raw, years)
        del history.lines["inventory"][2026]
        history.gaps.append(("inventory", 2026))
        return history
    monkeypatch.setattr(data, "build_history", gap)
    load(app)
    assert any("Inventory" in e.value for e in app.error)
    assert not app.metric
    app.number_input(key="RMD-gap-inventory-2026").set_value(945.6).run()
    assert not app.metric  # still needs the page
    app.text_input(key="RMD-page-inventory-2026").set_value("61").run()
    assert not app.exception
    assert metric(app, "Value per share").startswith("$")


def test_company_screen_shows_every_line_once(app):
    from filing_model.export import _name
    load(app)
    tables = "".join(m.value for m in app.tabs[0].markdown)
    for line in data.ALL_LINES:
        assert tables.count(f"<td>{_name(line).replace('&', '&amp;')}</td>") == 1, line


def test_reset_takes_the_sale_out_and_keeps_everything_else(app):
    load(app)
    app.number_input(key="RMD-interest_rate").set_value(6.0).run()
    app.text_area(key="RMD-reason-growth").set_value("Device demand.").run()
    app.toggle(key="RMD-selling").set_value(True).run()
    app.number_input(key="RMD-sale-0").set_value(220.0).run()
    app.number_input(key="RMD-sale-1").set_value(28.0).run()
    app.number_input(key="RMD-sale-2").set_value(28.0).run()
    assert any("still include the business" in w.value for w in app.warning)
    app.button(key="RMD-reset").click().run()
    assert not app.exception
    assert not any("still include the business" in w.value for w in app.warning)
    a, *_ = store.load("RMD", 2026)
    assert a.cost_of_sales_pct[0] == pytest.approx(.38456, abs=1e-5)
    assert a.interest_rate == pytest.approx(.06)
    assert a.reasons["growth"] == "Device demand."
    assert a.sale.revenue == 220


def test_filing_that_does_not_add_up_warns_beside_the_value(app, monkeypatch):
    monkeypatch.setattr(data, "check_subtotals", lambda h: ["Net income, FY2026: gap 20.6"])
    load(app)
    outside_tabs = [w.value for w in app.warning if "Company screen" in w.value]
    assert len(outside_tabs) == 1


def test_only_numbers_the_model_uses_are_asked_for(app, monkeypatch):
    real = data.build_history

    def gap(raw, years=5):
        history = real(raw, years)
        for line, year in (("inventory", 2022), ("basic_shares", 2026)):
            del history.lines[line][year]
            history.gaps.append((line, year))
        return history
    monkeypatch.setattr(data, "build_history", gap)
    load(app)
    assert not [n for n in app.number_input if "gap" in n.key]
    assert metric(app, "Value per share").startswith("$")
    assert any("Inventory (FY2022)" in c.value for c in app.caption)


@pytest.fixture
def with_peers(app):
    raw = json.loads((FIXTURE.parent / "peers.json").read_text())
    folder = data.CACHE / "peers"
    folder.mkdir()
    for ticker, filings in raw.items():
        (folder / f"{ticker}.json").write_text(json.dumps(filings))
    from datetime import date
    from filing_model.comps import PeerInput
    store.save_comps("RMD", PeerInput("RMD", forward_eps=12),
                     [PeerInput("SYK", 293.52, 15), PeerInput("DXCM", 81.24), PeerInput("MDT", 92.82)], date(2026, 12, 30))
    return app


def test_comps_screen(with_peers):
    app = load(with_peers)
    assert not any("share price" in i.value for i in app.tabs[3].info)  # looked up, so nothing to ask for
    text = " ".join(m.value for m in app.tabs[3].markdown)
    assert "SYK" in text and "EV / EBITDA" in text and "Median" in text
    assert "26,300.0" in text and "19,129.0" in text  # Stryker's twelve months and the piece behind it
    app.number_input(key="RMD-comps-adjust_revenue").set_value(-202.0).run()
    assert not app.exception
    assert store.load_comps("RMD")[0].adjust_revenue == -202


def test_new_peer_waits_for_a_click(with_peers, monkeypatch):
    from datetime import date
    from filing_model import peers
    from filing_model.comps import PeerInput
    asked = []

    def fetch(ticker):
        asked.append(ticker)
        raise data.ModelError(f"Couldn't find {ticker} at the SEC.")
    monkeypatch.setattr(peers, "fetch", fetch)
    store.save_comps("RMD", PeerInput("RMD"), [PeerInput("SYK", 293.52), PeerInput("NOPE", 1)], date(2026, 12, 30))
    app = load(with_peers)
    assert asked == []
    app.button(key="RMD-read-peers").click().run()
    assert asked == ["NOPE"]
    assert any("NOPE" in e.value for e in app.error)
    assert not app.exception


def test_a_blocked_ticker_cannot_be_a_peer(with_peers):
    from datetime import date
    from filing_model.comps import PeerInput
    store.save_comps("RMD", PeerInput("RMD"), [PeerInput("TMDX", 1)], date(2026, 12, 30))
    app = load(with_peers)
    app.button(key="RMD-read-peers").click().run()
    assert any("This ticker is blocked" in e.value for e in app.error)


def test_whole_number_adjustments_load(with_peers):
    from datetime import date
    from filing_model.comps import PeerInput
    store.save_comps("RMD", PeerInput("RMD", None, 12, -202, -51, -69), [PeerInput("SYK", 293)], date(2026, 12, 30))
    app = load(with_peers)
    assert not app.exception
    assert app.number_input(key="RMD-comps-adjust_revenue").value == -202


@pytest.fixture
def bank(app):
    raw = json.loads((FIXTURE.parent / "companies.json").read_text())["jpm"]
    (data.CACHE / "jpm.json").write_text(json.dumps(raw))
    peers_raw = json.loads((FIXTURE.parent / "peers.json").read_text())
    (data.CACHE / "peers").mkdir()
    for ticker in ("jpm", "bac", "wfc"):
        (data.CACHE / "peers" / f"{ticker}.json").write_text(json.dumps(peers_raw[ticker]))
    return app


def test_a_bank_gets_the_book_value_model(bank):
    app = load(bank, "jpm")
    assert metric(app, "Value per share").startswith("$") and metric(app, "Cost of equity")
    assert any("book value" in i.value for i in app.info)
    assert not app.get("download_button")[0].disabled
    before = metric(app, "Value per share")
    app.number_input(key="JPM-terminal_roe").set_value(12.0).run()
    assert not app.exception
    assert metric(app, "Value per share") != before
    again = load(AppTest.from_file(APP, default_timeout=30).run(), "jpm")
    assert again.number_input(key="JPM-terminal_roe").value == 12.0


def test_find_peers_fills_the_table(bank, monkeypatch):
    from filing_model import find_peers
    from filing_model.find_peers import Candidate
    ranked = [(Candidate(t, t, "6021", 1e11, False, False), "Picked by the app: same industry.") for t in ("BAC", "NOPE", "WFC")]
    monkeypatch.setattr(find_peers, "find", lambda ticker, revenue: ranked)

    def fetch(ticker):
        raise data.ModelError(f"Couldn't read {ticker}.")
    from filing_model import peers
    monkeypatch.setattr(peers, "fetch", fetch)
    app = load(bank, "jpm")
    app.button(key="JPM-find-peers").click().run()
    assert not app.exception and not app.error
    own, listed, _ = store.load_comps("JPM")
    assert [p.ticker for p in listed] == ["BAC", "WFC"] and listed[0].price == 238.0
    assert any("Skipped NOPE" in i.value for i in app.info)
    text = " ".join(m.value for m in app.tabs[3].markdown)
    assert "Price / book" in text and "EV / EBITDA" not in text


def test_a_dot_in_the_ticker_means_a_dash(app, monkeypatch):
    asked = []

    def unknown(ticker, years=5):
        asked.append(ticker)
        raise data.ModelError("no")
    monkeypatch.setattr(data, "fetch_history", unknown)
    load(app, "brk.b")
    assert asked == ["BRK-B"]
