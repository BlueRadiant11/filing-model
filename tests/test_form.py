import json
from datetime import date
from pathlib import Path

import pytest

from filing_model import store
from filing_model.data import ModelError, build_history, current_shares
from filing_model.engine import PendingSale, default_assumptions
from filing_model.form import from_table, still_default, to_table
from filing_model.valuation import MarketInputs

RMD = build_history(json.loads((Path(__file__).parent / "fixtures" / "rmd.json").read_text()))
MARKET = MarketInputs(.0507, 1.0, .045, .055, .02, .03, 238.32, current_shares(RMD))


def test_saved_work_comes_back_the_same(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "FOLDER", tmp_path)
    a = default_assumptions(RMD, PendingSale(220, 28, 28, 416, 2027))
    a.reasons["growth"] = "Device demand."
    manual = [{"line": "inventory", "year": 2022, "amount": 743.9, "page": "61"}]
    store.save("RMD", 2026, a, MARKET, date(2026, 12, 30), manual)
    assert store.load("RMD", 2026) == (a, MARKET, date(2026, 12, 30), manual)
    assert store.load("RMD", 2027) is None  # a new 10-K starts fresh and leaves the old work alone


def test_table_shows_history_and_reads_back(tmp_path):
    a = default_assumptions(RMD)
    table = to_table(RMD, a)
    assert table.loc["Revenue growth, %", "FY2026"] == pytest.approx(9.854, abs=.001)
    assert table.loc["Revenue growth, %", "FY2022"] is None or table.isna().loc["Revenue growth, %", "FY2022"]
    assert table.loc["Buybacks, $M", "FY2026"] == pytest.approx(700, abs=1)
    table.loc["Revenue growth, %", "FY2028"] = 5
    changed = from_table(table, a, RMD)
    assert changed.growth[1] == pytest.approx(.05)
    assert changed.growth[0] == pytest.approx(a.growth[0])
    assert changed.receivable_days == pytest.approx(a.receivable_days)


def test_blank_cell_is_named():
    a = default_assumptions(RMD)
    table = to_table(RMD, a)
    table.loc["Tax rate, %", "FY2029"] = None
    with pytest.raises(ModelError, match="Tax rate.*FY2029"):
        from_table(table, a, RMD)


def test_defaults_are_recognized():
    a, default = default_assumptions(RMD), default_assumptions(RMD)
    a.growth[2] = .03
    assert not still_default("growth", a, default)
    assert still_default("tax_rate", a, default)
