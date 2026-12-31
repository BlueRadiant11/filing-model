"""Ranking only. Searching the SEC is checked by hand, because the answers change with every filing."""

from filing_model.find_peers import ENOUGH, SP500, Candidate, rank, top_up


def make(ticker, sic="3841", revenue=1000, named=False, names=False, industry=""):
    return Candidate(ticker, ticker, sic, revenue, named, names, industry)


def test_a_named_competitor_beats_a_stranger_of_the_same_size():
    ranked = rank("3841", 1000, [make("STRANGER"), make("RIVAL", named=True, names=True)])
    assert [c.ticker for c, _ in ranked][0] == "RIVAL"


def test_closer_in_size_wins_when_nothing_else_differs():
    ranked = rank("3841", 1000, [make("SMALL", revenue=250), make("SAME", revenue=1100)])
    assert [c.ticker for c, _ in ranked][0] == "SAME"


def test_every_pick_says_why():
    assert all(why.startswith("Picked by the app") for _, why in rank("3841", 1000, [make("A"), make("B", named=True)]))


def test_the_largest_companies_get_peers_from_their_sector():
    revenues = {row[0]: 50e9 for row in SP500.values()}
    ranked = top_up("AAPL", "3571", 400e9, [], revenues)
    assert len(ranked) >= ENOUGH
    assert all(SP500[c.ticker][2] == SP500["AAPL"][2] and c.ticker != "AAPL" for c, _ in ranked)


def test_a_retailer_gets_retailers_before_car_makers():
    revenues = {row[0]: 50e9 for row in SP500.values()} | {SP500["WMT"][0]: 700e9, SP500["COST"][0]: 280e9, SP500["F"][0]: 185e9}
    picks = [c.ticker for c, _ in top_up("AMZN", "5961", 700e9, [], revenues)]
    assert picks[:2] == ["WMT", "COST"]
    assert "F" not in picks[:ENOUGH]
