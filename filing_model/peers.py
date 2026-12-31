"""The last twelve months for one company, built from its newest 10-K and 10-Qs.

Last twelve months = last full year + this year so far - the same stretch last year.
"""

import json
from dataclasses import dataclass
from datetime import date

from filing_model import data
from filing_model.data import ModelError, Value

FLOWS = ("revenue", "cost_of_sales", "operating_income", "da", "stock_comp", "net_income",
         "operating_cash_flow", "capex")
BALANCES = ("cash", "short_term_investments", "long_term_investments", "short_term_debt", "long_term_debt", "minority_interest", "equity",
            "total_assets")
# Banks and insurers are compared on earnings and book value, so only these have to be there.
BOOK_NEEDS = ("revenue", "net_income", "equity", "total_assets")


@dataclass
class Comparable:
    ticker: str
    name: str
    as_of: str
    flows: dict          # flows[line] -> [10-K year, this year so far, same stretch last year]
    prior_revenue: list  # the same three pieces, one year earlier
    balances: dict       # balances[line] -> Value
    cover_shares: float
    dilution: float
    problems: list       # sections that don't add up
    book: bool = False   # a bank, insurer or similar, compared on earnings and book value
    filed: str = ""      # when its newest filing came out

    def ltm(self, line):
        return twelve_months(self.flows[line])

    @property
    def shares(self):
        return self.cover_shares + self.dilution

    @property
    def growth(self):
        return self.ltm("revenue") / twelve_months(self.prior_revenue) - 1


def twelve_months(pieces):
    year, so_far, last_year = pieces
    return year.amount + so_far.amount - last_year.amount


def fetch(ticker):
    try:
        company, _ = data.find_company(ticker)
        annual = next((f for f in company.get_filings(form="10-K") if f.form == "10-K"), None)
        if annual is None:
            raise ModelError(f"{ticker} has no 10-K filings.")
        quarters = [f for f in company.get_filings(form="10-Q") if f.form == "10-Q"][:8]
        latest = next((f for f in quarters if str(f.period_of_report) > str(annual.period_of_report)), None)
        picked = {"annual": annual}
        if latest:
            end = date.fromisoformat(str(latest.period_of_report))
            picked["quarter"] = latest
            picked["year_ago"] = next(
                f for f in quarters if abs((end - date.fromisoformat(str(f.period_of_report))).days - 365) < 21)
        raw = {"ticker": ticker, "name": company.name, "sic": str(company.sic or "")}
        for key, filing in picked.items():
            report = filing.xbrl()
            raw[key] = data.read_filing(filing, report)
            if key != "year_ago":  # the newest filing is read last and wins
                raw["cover_shares"] = data.cover_share_count(report)
        return raw
    except ModelError:
        raise
    except Exception as error:
        raise ModelError(f"Couldn't read {ticker}'s latest filings from the SEC.") from error


def _days(filing):
    """The newest period on the income statement and the same one a year earlier."""
    days = sorted({d for row in filing["statements"]["income"] for d in row["values"]}, reverse=True)
    newest = date.fromisoformat(days[0]) if days else None
    before = [d for d in days if abs((newest - date.fromisoformat(d)).days - 365) < 21]
    if not before:
        raise ModelError("The filing has no figures for the year before, so there's nothing to compare.")
    return days[0], before[0]


def build(raw):
    annual, quarter, year_ago = raw["annual"], raw.get("quarter"), raw.get("year_ago")
    end, before = _days(annual)
    cover = raw["cover_shares"]
    year, problems = data.read_period(annual, end, cover)
    year_before, _ = data.read_period(annual, before, cover)
    newest = year
    if quarter:
        now, last = _days(quarter)
        so_far, more = data.read_period(quarter, now, cover)
        last_year, _ = data.read_period(quarter, last, cover)
        two_years, _ = data.read_period(year_ago, _days(year_ago)[1], cover)
        problems, newest, end = problems + more, so_far, now
    else:
        nothing = {line: Value(0.0, "no newer 10-Q", end, annual["accession"], annual["url"]) for line in FLOWS}
        so_far = last_year = two_years = nothing

    amount = lambda line: newest[line].amount if line in newest else 0.0
    book = data.uses_book_value(raw.get("sic"), amount("equity"), amount("total_assets"))
    if book:
        blank = lambda: Value(0.0, "not filed", end, annual["accession"], annual["url"])
        for part in (year, so_far, last_year, newest):
            if "common_income" in part and part["net_income"].amount * .7 < part["common_income"].amount:
                part["net_income"] = part["common_income"]
            for line in (*FLOWS, *BALANCES):
                if line not in BOOK_NEEDS:
                    part.setdefault(line, blank())
    missing = {line.replace("_", " ") for line in FLOWS for part in (year, so_far, last_year) if line not in part}
    missing |= {line.replace("_", " ") for line in BALANCES if line not in newest}
    if any("revenue" not in part for part in (year_before, two_years)):
        missing.add("the year before's revenue")
    if missing or cover is None:
        raise ModelError(f"{raw['ticker']}'s filings don't give a clear figure for "
                         f"{', '.join(sorted(missing)) or 'shares outstanding'}, so it can't be compared.")
    dilution = 0.0
    if "basic_shares" in newest and "diluted_shares" in newest:
        diluted = newest["diluted_shares"].amount
        dilution = max(0.0, diluted - newest["basic_shares"].amount)
        if diluted > 0 and not data.usable_cover(cover, diluted):
            cover, dilution = diluted, 0.0
    return Comparable(
        raw["ticker"], raw["name"], end,
        {line: [year[line], so_far[line], last_year[line]] for line in FLOWS},
        [year_before["revenue"], last_year["revenue"], two_years["revenue"]],
        {line: newest[line] for line in BALANCES}, cover, dilution,
        [] if book else sorted(set(problems)), book, (quarter or annual).get("filed") or end)


def _path(ticker):
    return data.CACHE / "peers" / f"{ticker.lower()}.json"


def load_saved(ticker):
    path = _path(ticker)
    raw = json.loads(path.read_text()) if path.exists() else {}
    return build(raw) if "sic" in raw else None  # files saved before the industry code was kept are read again


def load(ticker, refresh=False):
    saved = None if refresh else load_saved(ticker)
    if saved:
        return saved
    raw = fetch(ticker)
    comparable = build(raw)
    _path(ticker).parent.mkdir(parents=True, exist_ok=True)
    _path(ticker).write_text(json.dumps(raw))
    return comparable
