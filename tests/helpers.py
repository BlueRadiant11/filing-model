from filing_model.data import ALL_LINES, History, Value


def make_history(year=2025, **amounts):
    """A one-year company. Lines not given are zero."""
    lines = {line: {year: Value(float(amounts.get(line, 0)), line, f"{year}-12-31", "a", "u")}
             for line in ALL_LINES}
    return History("TEST", 1, "Test Co", [year], {year: f"{year}-12-31"}, lines, [], [])


# Assets 800 = liabilities 300 + equity 500.
SMALL = dict(
    revenue=1000, cost_of_sales=400, rnd=50, sga=200, other_operating=50, operating_income=300,
    pretax_income=300, tax=75, net_income=225, diluted_shares=10, da=40, stock_comp=10,
    capex=-50, dividends=-20, buybacks=-30,
    cash=100, receivables=100, inventory=80, other_current_assets=30, total_current_assets=310,
    ppe=250, intangibles=50, goodwill=150, other_noncurrent_assets=40, total_assets=800,
    payables=40, short_term_debt=50, other_current_liabilities=25, total_current_liabilities=115,
    long_term_debt=150, other_noncurrent_liabilities=35, total_liabilities=300, equity=500,
)
