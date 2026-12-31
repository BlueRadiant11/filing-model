"""Fetch 10-Ks, map them to the model's lines, and check that they add up.

fetch_raw() is the only function that uses the network. It returns plain data that can be
saved and re-read, so everything after it works offline.
"""

import json
import os
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

from filing_model import lines as L
from filing_model.reader import MILLION, READERS, Statement, Value, tolerance_for as _tolerance

ROOT = Path(__file__).resolve().parent.parent
CACHE = ROOT / "data" / "cache"

BLOCKED_TICKER = "TMDX"
BLOCKED_CIK = 1756262


class ModelError(Exception):
    """A problem to show the user as one plain sentence."""


@dataclass
class History:
    ticker: str
    cik: int
    name: str
    years: list
    fiscal_year_ends: dict
    lines: dict      # lines[line][year] -> Value
    gaps: list       # [(line, year)]
    restated: list   # [(line, year, older amount, newest amount)]
    cover_shares: float | None = None  # millions, from the newest 10-K's cover page
    filed: str = ""                    # when the newest 10-K was filed
    unexplained: list = field(default_factory=list)  # [(section, year, gap)] moved into an "other" line
    book: bool = False                 # valued on book value: banks, insurers, and filings with too little detail
    note: str = ""                     # what to know about the choice of model


# ---------- fetching ----------

def require_identity():
    load_dotenv(ROOT / ".env")
    if not os.environ.get("EDGAR_IDENTITY"):
        raise ModelError('The SEC needs a contact email: add EDGAR_IDENTITY="you@example.com" to the .env file.')


def check_company(ticker, cik):
    if ticker.upper() == BLOCKED_TICKER or int(cik) == BLOCKED_CIK:
        raise ModelError("This ticker is blocked.")


def uses_book_value(sic, equity, assets):
    """Banks, insurers, and brokers or asset managers whose balance sheet is mostly other people's money."""
    code = int(sic or 0)
    return (6000 <= code < 6200 or (6300 <= code < 6400 and code != 6324)  # 6324 is health plans
            or (code in (6211, 6282) and bool(equity and assets) and equity / assets < .15))


def _choose_model(history, sic):
    """(use the book value model?, note). sic is the SEC's industry code."""
    code, year = int(sic or 0), history.years[-1]
    at = lambda line: history.lines[line][year].amount if year in history.lines[line] else None
    if uses_book_value(sic, at("equity"), at("total_assets")):
        return True, ("Banks, insurers and firms that hold clients' money borrow as part of their business, so free "
                      "cash flow says little about them. This one is valued on book value and the return it earns on it.")
    if any(year not in history.lines[line] for line in L.ESSENTIAL):
        return True, "The 10-K doesn't show enough detail for a cash flow model, so this one uses book value."
    if code == 6798:
        return False, ("This is a REIT. Investors usually value REITs on funds from operations (net income plus "
                       "real estate depreciation), so treat the DCF as one input among several.")
    return False, ""


def find_company(ticker):
    if ticker.upper() == BLOCKED_TICKER:
        check_company(ticker, 0)
    require_identity()
    from edgar import Company

    try:
        company = Company(ticker)
        cik = int(company.cik)
    except Exception as error:
        raise ModelError(f"Couldn't find {ticker.upper()} at the SEC, or the SEC couldn't be reached.") from error
    if cik <= 0:
        raise ModelError(f"Couldn't find {ticker.upper()} at the SEC.")
    check_company(ticker, cik)
    return company, cik


def read_filing(filing, report):
    statements = report.statements
    return {
        "accession": filing.accession_no,
        "url": filing.homepage_url,
        "period": str(filing.period_of_report),
        "filed": str(filing.filing_date),
        "statements": {
            "income": _with_shares(_rows(statements.income_statement()), report),
            "balance": _rows(statements.balance_sheet()),
            "cash_flow": _rows(statements.cash_flow_statement()),
        },
    }


def fetch_raw(ticker, years=5):
    company, cik = find_company(ticker)
    filings = [f for f in company.get_filings(form="10-K") if f.form == "10-K"][:years]
    if not filings:
        raise ModelError(f"{ticker.upper()} has no 10-K filings, so there's nothing to model. If {company.name} is a new "
                         "holding company or a recent spin-off, its history may sit under the old company's name. "
                         "Foreign companies file 20-Fs, which this app doesn't read.")
    out = []
    for filing in filings:
        report = filing.xbrl()
        if not out:
            cover_shares = cover_share_count(report)
        out.append(read_filing(filing, report))
    return {"ticker": ticker.upper(), "cik": cik, "name": company.name, "sic": str(company.sic or ""),
            "cover_shares": cover_shares, "filings": out}


def cover_share_count(report):
    """Shares actually outstanding, all classes added together, in millions."""
    facts = report.facts.to_dataframe()  # the library's query drops the field that names the subsidiary
    return add_share_classes(facts[facts["concept"].str.endswith("EntityCommonStockSharesOutstanding")].to_dict("records"))


def add_share_classes(rows):
    """rows are the cover page's share counts: one per class, and sometimes one per subsidiary or per date."""
    rows = [r for r in rows if r["numeric_value"] == r["numeric_value"]]
    owner = lambda r: str(r.get("dim_dei_LegalEntityAxis") or "nan")
    if any(owner(r) == "nan" for r in rows):  # utilities file together with their subsidiaries
        rows = [r for r in rows if owner(r) == "nan"]
    elif rows:
        rows = [r for r in rows if owner(r) == owner(rows[0])]
    rows = [r for r in rows if not re.search("Preferred|FullyDiluted", str(r.get("dim_us-gaap_StatementClassOfStockAxis")))]
    newest = max((str(r.get("period_instant")) for r in rows), default=None)
    counts = [r["numeric_value"] for r in rows if str(r.get("period_instant")) == newest]
    return float(sum(counts)) / MILLION if counts else None


SHARE_RANGE = (.85, 1.2)  # how far the newest count can be from the year's average and still describe the same company


def usable_cover(cover, diluted):
    """Outside the range the count isn't comparable: classes worth different amounts (Berkshire A and B),
    or a merger since the balance sheet date, whose shares arrived before its business did."""
    return bool(cover) and diluted > 0 and SHARE_RANGE[0] < cover / diluted < SHARE_RANGE[1]


def _with_shares(rows, report):
    """Some companies leave share counts off the income statement and put them in a note."""
    for line in ("basic_shares", "diluted_shares"):
        concept = L.INCOME[line][0]
        if any(row["concept"].endswith(concept) for row in rows):
            continue
        facts = report.facts.query().by_concept(concept).to_dataframe()
        values = {}
        for _, fact in facts.iterrows():
            days = (date.fromisoformat(str(fact["period_end"])) - date.fromisoformat(str(fact["period_start"]))).days
            end = str(fact["period_end"])  # longest period, then the largest: all share classes together
            values[end] = max(values.get(end, (0, 0)), (days, float(fact["numeric_value"])))
        if values:
            rows.append({"concept": "us-gaap_" + concept, "label": "From the earnings per share note",
                         "values": {end: amount for end, (_, amount) in values.items()}})
    return rows


def _rows(statement):
    """Filed lines in filed order, company-wide totals only, no headings."""
    frame = statement.to_dataframe()
    # A 10-Q shows the quarter and the year to date. Reading the longer one last keeps it.
    columns = sorted((c for c in frame.columns if re.match(r"\d{4}-\d\d-\d\d", str(c))),
                     key=lambda c: 0 if "(Q" in str(c) else 1)
    dates = {c: str(c)[:10] for c in columns}
    rows, others = [], {}
    for _, row in frame.iterrows():
        if bool(row.get("dimension")):  # one segment or subsidiary: kept only to check a total that doesn't tie
            for c, day in dates.items():
                if isinstance(row[c], (int, float)) and row[c] == row[c]:
                    others.setdefault(row["concept"], {}).setdefault(day, []).append(float(row[c]))
            continue
        values = {day: float(row[c]) for c, day in dates.items()
                  if isinstance(row[c], (int, float)) and row[c] == row[c]}
        if values:
            parent, weight = row.get("parent_concept"), row.get("weight")
            rows.append({"concept": row["concept"], "label": row["label"], "values": values,
                         # The filing's own addition tree: which line this rolls up into, and its sign there.
                         "parent": parent if isinstance(parent, str) else None,
                         "weight": float(weight) if isinstance(weight, (int, float)) and weight == weight else None})
    for row in rows:
        if row["concept"] in others:
            row["also"] = others[row["concept"]]
    return rows


# ---------- mapping ----------

ALL_LINES = list(dict.fromkeys(
    line for _, parts, total in L.SECTIONS for line in [*parts, total])) + ["basic_shares", "diluted_shares"]


def _map_statement(name, filing, day):
    """(lines, unexplained differences) for one statement and period."""
    statement = Statement(name, filing["statements"][name], day, filing)
    return READERS[name](statement) if statement.rows else ({}, [])


def _add(value, label, amount):
    value.components.append((label, amount))
    value.amount += amount
    value.label = label if value.label == "not filed" else f"{value.label}; {label}"


def _fix_share_scale(found, cover):
    """A few companies file share counts in millions or thousands instead of single shares."""
    for line in ("basic_shares", "diluted_shares"):
        value = found.get(line)
        if cover and value and value.amount > 0:
            for scale in (1e3, 1e6):
                if .3 < cover / value.amount / scale < 3:
                    found[line] = Value(value.amount * scale, value.label, value.period, value.accession, value.url,
                                        [(l, a * scale) for l, a in value.components])
                    break


def _join_statements(found):
    """The cash flow can start from income before minority interests. Carry that share across."""
    start = found.pop("cash_flow_start", None)
    if start and "net_income" in found and "other_operating_cash" in found:
        share = start.amount - found["net_income"].amount
        if abs(share) > 1e-9:
            _add(found["other_operating_cash"], "Income before minority interests, less net income", share)


def _section_gap(found, parts, total):
    present = [p for p in parts if p in found]
    gap = found[total].amount - sum(parts[p] * found[p].amount for p in present)
    return gap, _tolerance([found[total].amount, *(found[p].amount for p in present)])


def _settle(found, filing, day):
    """Make every section tie, so the model can run. A real difference goes in the 'other' line, labeled,
    and is returned so the screen can warn about it."""
    blank = lambda: Value(0.0, "not filed", day, filing["accession"], filing["url"])
    problems = []
    if "total_assets" in found and "equity" in found and "total_liabilities" in found:
        gap, tolerance = _section_gap(found, {"total_liabilities": 1, "minority_interest": 1, "equity": 1}, "total_assets")
        if abs(gap) > tolerance:
            _add(found["total_liabilities"], "Difference in the filing data", gap)
            problems.append(("Balance sheet", gap))
    for name, parts, total in L.SECTIONS:
        if total not in found:
            if total not in ("change_in_cash", "investing_cash_flow", "financing_cash_flow"):
                continue
            found[total] = Value(sum(k * found[p].amount for p, k in parts.items() if p in found),
                                 "Worked out: the lines above added up", day, filing["accession"], filing["url"])
        if any(p in L.ESSENTIAL and p not in found for p in parts):
            continue
        for p in parts:
            found.setdefault(p, blank())
        gap, tolerance = _section_gap(found, parts, total)
        other = L.CATCH_ALL.get(name)
        if other and abs(gap) > tolerance:
            if name == "Change in cash":  # cash inside businesses held for sale; the model doesn't use it
                _add(found[other], "Other changes in cash", gap)
                continue
            _add(found[other], "Difference in the filing data", gap * parts[other])
            problems.append((name, gap))
    return problems


def _place_rounding(found):
    """Rounded figures can miss their total by a million or two. Show that inside the 'other' line."""
    for _, parts, total in L.SECTIONS:
        other = next((p for p in parts if p.startswith("other_")), None)
        if total not in L.BALANCE_TOTALS or other is None or total not in found or any(p not in found for p in parts):
            continue
        gap, tolerance = _section_gap(found, parts, total)
        if 1e-6 < abs(gap) <= tolerance:
            _add(found[other], "Rounding in the filing", gap)


def read_period(filing, day, cover=None):
    """Every model line for one period of one filing, plus any section that doesn't add up."""
    values = {}
    notes = []
    for name in READERS:
        found, off = _map_statement(name, filing, day)
        values.update(found)
        notes += off
    _join_statements(values)
    _fix_share_scale(values, cover)
    notes += _settle(values, filing, day)
    return values, sorted({name for name, _ in notes})


def _fiscal_year(day):
    """A 52-week year can end in the first days of January. That is still last year's report."""
    end = date.fromisoformat(day)
    return end.year - 1 if end.month == 1 and end.day <= 7 else end.year


def build_history(raw, years=5):
    filings = sorted(raw["filings"], key=lambda f: f["period"], reverse=True)
    ends = {_fiscal_year(f["period"]): f["period"] for f in filings[:years]}
    lines = {line: {} for line in (*ALL_LINES, "common_income")}
    restated, unexplained = [], []
    for year, day in sorted(ends.items()):
        values = {}
        notes = []
        for name in READERS:
            # A whole statement comes from one 10-K. Mixing two double-counts renamed lines.
            read = [r for r in (_map_statement(name, f, day) for f in filings) if r[0]]
            if not read:
                continue
            versions = [found for found, _ in read]
            notes += read[0][1]
            values.update(versions[0])
            for older in versions[1:]:
                restated += [(line, year, older[line].amount, versions[0][line].amount)
                             for line in older if line in versions[0]
                             and abs(older[line].amount - versions[0][line].amount) > .6]
        _join_statements(values)
        _fix_share_scale(values, raw.get("cover_shares"))
        filing = next(f for f in filings if f["period"] == day)
        notes += _settle(values, filing, day)
        unexplained += [(name, year, gap) for name, gap in notes]
        _place_rounding(values)
        for line, value in values.items():
            lines[line][year] = value
    gaps = [(line, year) for line in ALL_LINES for year in sorted(ends) if year not in lines[line]]
    history = History(raw["ticker"], raw["cik"], raw["name"], sorted(ends), ends, lines, gaps, restated,
                      raw.get("cover_shares"), filings[0].get("filed") or filings[0]["period"], unexplained)
    newest = ends[history.years[-1]]
    if history.years[-1] not in lines["net_income"]:
        raise ModelError(f"{history.name}'s newest 10-K doesn't show a full year of income to {newest}. That happens "
                         "when a merger or a new owner splits the year in two, and there's no clean year to start from.")
    history.book, history.note = _choose_model(history, raw.get("sic"))
    return history


def needed_gaps(history):
    """Missing numbers the model can't run without: the last year, and the revenue before it."""
    year = history.years[-1]
    if history.book:
        return [(line, y) for line, y in history.gaps if y == year and line in ("net_income", "equity", "diluted_shares")]
    return [(line, y) for line, y in history.gaps if y == year and line != "basic_shares"]


def current_shares(history):
    """Shares that exist now plus options and awards. The year's average would still count
    shares already bought back, while the cash spent on them is gone."""
    year = history.years[-1]
    diluted = history.lines["diluted_shares"][year].amount
    if year not in history.lines["basic_shares"] or not usable_cover(history.cover_shares, diluted):
        return diluted
    return history.cover_shares + max(0.0, diluted - history.lines["basic_shares"][year].amount)


def check_subtotals(history):
    problems = [f"{name}, FY{year}: the lines miss the filing's total by {abs(gap):,.1f}, so the difference "
                f"is in the 'other' line" for name, year, gap in history.unexplained]
    for name, parts, total in L.SECTIONS:
        for year in history.years:
            if year not in history.lines[total]:
                continue
            amounts = {p: history.lines[p][year].amount for p in parts if year in history.lines[p]}
            added = sum(parts[p] * amount for p, amount in amounts.items())
            reported = history.lines[total][year].amount
            if abs(added - reported) > _tolerance([reported, *amounts.values()]):
                problems.append(f"{name}, FY{year}: lines add to {added:,.1f}, the filing says "
                                f"{reported:,.1f} (gap {abs(reported - added):,.1f})")
    return problems


# ---------- saving ----------

def save_raw(raw):
    CACHE.mkdir(parents=True, exist_ok=True)
    (CACHE / f"{raw['ticker'].lower()}.json").write_text(json.dumps(raw, indent=1))


def load_saved(ticker):
    path = CACHE / f"{ticker.lower()}.json"
    raw = json.loads(path.read_text()) if path.exists() else {}
    return build_history(raw) if "sic" in raw else None  # files saved before the industry code was kept are read again


def fetch_history(ticker, years=5):
    try:
        raw = fetch_raw(ticker, years)
    except ModelError:
        raise
    except Exception as error:
        raise ModelError(f"Couldn't read {ticker.upper()}'s 10-Ks from the SEC. "
                         "Check your connection and try again.") from error
    history = build_history(raw, years)
    save_raw(raw)
    return history
