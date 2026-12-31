"""Save assumptions and reasoning, one file per company and fiscal year."""

import json
from dataclasses import asdict
from datetime import date

from filing_model.book_value import BookAssumptions
from filing_model.comps import PeerInput
from filing_model.data import ROOT
from filing_model.engine import Assumptions, PendingSale
from filing_model.valuation import MarketInputs

FOLDER = ROOT / "data" / "assumptions"


def _path(ticker, year, book=False):
    # A new 10-K shifts every projected year, so it gets its own file.
    return FOLDER / f"{ticker.lower()}-fy{year}{'-book' if book else ''}.json"


def _write(path, content):
    FOLDER.mkdir(parents=True, exist_ok=True)
    draft = path.with_suffix(".tmp")
    draft.write_text(json.dumps(content, indent=1))
    draft.replace(path)  # a crash can't leave half a file


def save(ticker, year, assumptions, market, today, manual):
    _write(_path(ticker, year, isinstance(assumptions, BookAssumptions)), {"assumptions": asdict(assumptions), "market": asdict(market),
                                 "valuation_date": today.isoformat(), "manual": manual})


def load(ticker, year, book=False):
    """(assumptions, market inputs, valuation date, hand-typed values), or None."""
    path = _path(ticker, year, book)
    if not path.exists():
        return None
    saved = json.loads(path.read_text())
    fields = saved["assumptions"]
    if fields.get("sale"):
        fields["sale"] = PendingSale(**fields["sale"])
    return ((BookAssumptions if book else Assumptions)(**fields), MarketInputs(**saved["market"]),
            date.fromisoformat(saved["valuation_date"]), saved["manual"])


def save_comps(ticker, subject, peers, price_date):
    _write(FOLDER / f"{ticker.lower()}-comps.json",
           {"subject": asdict(subject), "peers": [asdict(p) for p in peers], "price_date": price_date.isoformat()})


def load_comps(ticker):
    """(the company's own inputs, peers, date of the prices), or None."""
    path = FOLDER / f"{ticker.lower()}-comps.json"
    if not path.exists():
        return None
    saved = json.loads(path.read_text())
    return (PeerInput(**saved["subject"]), [PeerInput(**p) for p in saved["peers"]],
            date.fromisoformat(saved["price_date"]))
