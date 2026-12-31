"""Pick comparable companies for any ticker, from SEC data and a saved list of the S&P 500 by industry.

A candidate shares the company's industry code, or works in a related industry and one of the
two names the other in its 10-K. Candidates are ranked on those links and on how close they are in size.
The very largest companies have few real peers that way, so the list is topped up from their S&P sector.
"""

import json
import math
import os
import re
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path

from filing_model import data
from filing_model.data import ModelError

REVENUE_TAGS = ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "RevenuesNetOfInterestExpense")
FILLER = (r"\b(incorporated|inc|corporation|corp|company|companies|co|ltd|limited|plc|llc|lp|holdings?|group|the|com|"
          r"international|nv|sa|de|new|class [a-c])\b\.?")
SIZE_LIMIT = 10  # skip companies more than ten times bigger or smaller
# Where each SEC industry division starts: farming, mining, building, manufacturing, transport and utilities,
# wholesale, retail, finance, services, government.
ENOUGH = 6   # top up the list if fewer are found
# {ticker: [SEC number, SEC industry code, sector, industry]}. Used only for picking peers, so a stale list does little harm.
SP500 = json.loads((Path(__file__).parent / "sp500.json").read_text())
DIVISIONS = (1, 10, 15, 20, 40, 50, 52, 60, 70, 90)


@dataclass
class Candidate:
    ticker: str
    name: str
    sic: str
    revenue: float            # dollars
    named_by_company: bool    # the company's 10-K names it near talk of competition
    names_company: bool       # its own 10-K names the company
    industry: str = ""        # its S&P industry, if it's in the S&P 500


def division(sic):
    return max((start for start in DIVISIONS if start <= int(sic[:2])), default=0) if sic[:2].isdigit() else None


def short_name(name):
    name = re.sub(r"[/\\].*$", "", name)
    return re.sub(r"\s+", " ", re.sub(FILLER, " ", re.sub(r"[.,]", " ", name), flags=re.I)).strip(" &-")


def named_as_competitor(name, text):
    """True if the name appears, spelled as a name, close to the word 'competitor' or similar."""
    name = short_name(name)
    if len(name) < 3:
        return False
    for match in re.finditer(rf"\b{re.escape(name)}\b", text, re.I):
        near = text[max(0, match.start() - 600):match.end() + 600]
        if match.group()[0].isupper() and re.search(r"\bcompet", near, re.I):
            return True
    return False


def rank(sic, revenue, candidates, industry=""):
    """Best first, as (Candidate, why it was picked)."""
    scored = []
    for c in candidates:
        same, twin = c.sic == sic, bool(industry) and c.industry == industry
        group = c.sic[:2] == sic[:2]
        related = division(c.sic) == division(sic)
        links = c.named_by_company + c.names_company
        size = abs(math.log10(c.revenue / revenue))
        if size > math.log10(SIZE_LIMIT) or not (same or twin or (group and links) or (related and links == 2)):
            continue
        score = 1.5 * c.named_by_company + c.names_company + same + 1.5 * twin + .5 * group - 1.5 * size
        why = [f"same S&P industry ({industry})" if twin else "same SEC industry code" if same else "related industry"]
        if c.named_by_company:
            why.append("named near competition in the company's 10-K")
        if c.names_company:
            why.append("names the company in its own 10-K")
        why.append(f"revenue {c.revenue / revenue:.1f}x as large")
        scored.append((score, c, "Picked by the app: " + ", ".join(why) + "."))
    scored.sort(key=lambda row: (-row[0], row[1].ticker))
    return [(c, why) for _, c, why in scored]


def top_up(ticker, sic, revenue, ranked, revenues):
    """Add the companies closest in size from the same S&P sector, or the same broad SEC industry."""
    taken = {c.ticker for c, _ in ranked} | {ticker}
    sector = SP500[ticker][2] if ticker in SP500 else None
    # Manufacturing (20-39) and finance (60-67) are too broad to say two companies are alike. Retail and transport aren't.
    line_of_work = division(sic) if not ("20" <= sic[:2] < "40" or "60" <= sic[:2] < "70") else None
    extra = []
    for other, (cik, code, their_sector, industry) in SP500.items():
        size = revenues.get(cik, 0)
        alike = bool(line_of_work) and division(code) == line_of_work
        if data.uses_book_value(code, 0, 0) != data.uses_book_value(sic, 0, 0):
            continue
        if other in taken or size <= 0 or not (their_sector == sector if sector else code[:2] == sic[:2]) and not alike:
            continue
        related = code[:2] == sic[:2]
        extra.append((abs(math.log10(size / revenue)) - .3 * related - alike, other, code, size, industry, alike))
    sector_name = f"the same S&P sector ({sector})" if sector else "a related SEC industry"
    for _, other, code, size, industry, alike in sorted(extra)[:max(0, 2 * ENOUGH - len(ranked))]:
        where = "the same broad SEC industry group" if alike else sector_name
        ranked = ranked + [(Candidate(other, other, code, size, False, False, industry),
                            f"Picked by the app: one of the closest in size from {where}, because few close peers "
                            f"exist, revenue {size / revenue:.1f}x as large.")]
    return ranked


# ---------- network ----------

def _get(url):
    for attempt in range(3):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": os.environ["EDGAR_IDENTITY"]})
            with urllib.request.urlopen(request, timeout=20) as reply:
                body = reply.read()
            time.sleep(.12)  # the SEC allows ten requests a second
            return body
        except Exception:
            if attempt == 2:
                raise
            time.sleep(1 + attempt)


@lru_cache
def _revenues():
    """Last year's revenue for every company that files with the SEC. The newest year wins."""
    found = {}
    for year in (date.today().year - 2, date.today().year - 1):
        latest = {}
        for tag in REVENUE_TAGS:
            try:
                rows = json.loads(_get(f"https://data.sec.gov/api/xbrl/frames/us-gaap/{tag}/USD/CY{year}.json"))["data"]
            except Exception:
                continue
            for row in rows:
                latest[row["cik"]] = max(latest.get(row["cik"], 0), row["val"])
        found.update(latest)
    return found


def _same_industry(sic):
    ciks = set()
    for start in range(0, 1000, 100):
        page = _get("https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&type=10-K&count=100&output=atom"
                    f"&SIC={sic}&start={start}").decode("latin1")
        found = re.findall(r"<cik>(\d+)</cik>", page)
        ciks.update(int(cik) for cik in found)
        if len(found) < 100:
            break
    return ciks


def _companies_naming(name):
    """Companies whose recent 10-K contains the name -> their industry code."""
    found = {}
    today = date.today()
    for start in (0, 100, 200):
        query = urllib.parse.urlencode({"q": f'"{name}"', "forms": "10-K", "dateRange": "custom", "from": start,
                                        "startdt": today - timedelta(days=400), "enddt": today})
        hits = json.loads(_get("https://efts.sec.gov/LATEST/search-index?" + query))["hits"]["hits"]
        for hit in hits:
            source = hit["_source"]
            for cik in source["ciks"]:
                found[int(cik)] = (source.get("sics") or [""])[0]
        if len(hits) < 100:
            break
    return found


def _newest_text(company):
    annual = next(f for f in company.get_filings(form="10-K") if f.form == "10-K")
    return re.sub(r"\s+", " ", annual.text())


def find(ticker, revenue):
    """Ranked (Candidate, why) for any company. revenue is in $ millions."""
    company, cik = data.find_company(ticker)
    sic = str(company.sic or "")
    try:
        with ThreadPoolExecutor(4) as pool:  # four separate sources, so ask for them together
            waiting = pool.submit(_newest_text, company), pool.submit(_revenues), pool.submit(_same_industry, sic)
            mentions = pool.submit(_companies_naming, short_name(company.name))
            listed = {}
            for row in json.loads(_get("https://www.sec.gov/files/company_tickers.json")).values():
                listed.setdefault(row["cik_str"], (row["ticker"], row["title"]))
            text, revenues, industry = [w.result() for w in waiting]
    except Exception as error:
        raise ModelError(f"Couldn't search the SEC for companies like {ticker}. Try again in a minute.") from error
    try:
        naming = mentions.result()
    except Exception:
        naming = {}  # the text search is down sometimes; the industry code still works
    known = {row[0]: row for row in SP500.values()}
    subject = SP500.get(ticker.upper(), [None, "", "", ""])[3]
    twins = {row[0] for row in SP500.values() if subject and row[3] == subject}
    candidates = []
    for other in industry | set(naming) | twins:
        if other == cik or other not in listed or revenues.get(other, 0) <= 0:
            continue
        symbol, name = listed[other]
        if symbol == data.BLOCKED_TICKER:
            continue
        code = sic if other in industry else naming.get(other) or known[other][1]
        if data.uses_book_value(code, 0, 0) != data.uses_book_value(sic, 0, 0):
            continue  # a bank can't be compared with a manufacturer
        candidates.append(Candidate(symbol, name, code, revenues[other],
                                    named_as_competitor(name, text), other in naming,
                                    known.get(other, ("",) * 4)[3]))
    ranked = rank(sic, revenue * 1e6, candidates, subject)
    return ranked if len(ranked) >= ENOUGH else top_up(ticker.upper(), sic, revenue * 1e6, ranked, revenues)
