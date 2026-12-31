import json
from datetime import date
from pathlib import Path

import formulas
import pytest
from openpyxl import load_workbook

from filing_model.data import ALL_LINES, build_history, current_shares
from filing_model.engine import PendingSale, default_assumptions, project
from filing_model.export import MODEL_LINES, export
from filing_model.valuation import MarketInputs, value

RMD = build_history(json.loads((Path(__file__).parent / "fixtures" / "rmd.json").read_text()))
TODAY = date(2026, 12, 30)
MARKET = MarketInputs(.0507, 1.0, .045, .055, .02, .03, 238.32, current_shares(RMD))
SALE = PendingSale(220, 28, 28, 416, 2027)
LATE_SALE = PendingSale(220, 28, 28, 416, 2029)


def recalculate(path):
    """Work out every formula without Excel or the app."""
    solution = formulas.ExcelModel().loads(str(path)).finish().calculate()
    values = {}
    for key, cell in solution.items():
        if isinstance(key, str) and "!" in key and ":" not in key:
            sheet, ref = key.rsplit("!", 1)
            values[sheet.split("]")[-1].strip("'").upper(), ref] = cell.value[0, 0]
    return lambda sheet, ref: values[sheet.upper(), ref]


def build(tmp_path, sale, change=None):
    a = default_assumptions(RMD, sale)
    if change:
        change(a)
    path = tmp_path / "model.xlsx"
    return a, path, export(RMD, a, MARKET, TODAY, path)


@pytest.mark.parametrize("sale", [None, SALE, LATE_SALE], ids=["no sale", "sale", "late sale"])
def test_workbook_matches_the_app(tmp_path, sale):
    a, path, cells = build(tmp_path, sale)
    projection = project(RMD, a)
    v = value(projection, RMD, a, MARKET, TODAY)
    at = recalculate(path)
    for line in MODEL_LINES:
        for year in projection.years:
            assert at("Model", cells[line, year]) == pytest.approx(
                projection.lines[line][year], abs=1e-6), (line, year)
    assert at("DCF", cells["per_share"]) == pytest.approx(v.per_share, abs=.01)
    assert at("DCF", cells["enterprise_value"]) == pytest.approx(v.enterprise_value, abs=.01)
    assert at("DCF", cells["wacc"]) == pytest.approx(v.wacc)
    for i in range(5):
        for j in range(5):
            assert at("DCF", cells["grid", i, j]) == pytest.approx(v.grid.per_share[i][j], abs=.01)
    assert at("Checks", cells["status"]) == "PASS"


def test_changing_an_input_in_excel_matches_the_app(tmp_path):
    a, path, cells = build(tmp_path, SALE)
    before = recalculate(path)("DCF", cells["per_share"])
    book = load_workbook(path)
    book["Assumptions"][cells["input", "growth", 2028]] = .02
    book.save(path)
    a.growth[1] = .02
    expected = value(project(RMD, a), RMD, a, MARKET, TODAY).per_share
    assert expected != pytest.approx(before, abs=1)
    assert recalculate(path)("DCF", cells["per_share"]) == pytest.approx(expected, abs=.01)


def test_checks_sheet_catches_a_typed_over_cell(tmp_path):
    _, path, cells = build(tmp_path, SALE)
    book = load_workbook(path)
    book["Model"][cells["cash", 2028]] = 1
    book.save(path)
    assert recalculate(path)("Checks", cells["status"]) == "FAIL"


def test_every_projected_cell_is_a_formula(tmp_path):
    _, path, cells = build(tmp_path, SALE)
    book = load_workbook(path)
    for line in MODEL_LINES:
        for year in range(2027, 2032):
            assert str(book["Model"][cells[line, year]].value).startswith("="), (line, year)
    for row in book["DCF"].iter_rows(min_col=2):
        for cell in row:
            assert not isinstance(cell.value, (int, float)), cell.coordinate


def test_historicals_carry_their_sources(tmp_path):
    _, path, cells = build(tmp_path, None)
    sheet = load_workbook(path)["Historicals"]
    for line in ALL_LINES:
        for year in RMD.years:
            cell = sheet[cells["history", line, year]]
            assert cell.value == pytest.approx(RMD.lines[line][year].amount)
            assert cell.hyperlink.target.startswith("https://www.sec.gov/")


def test_summary_lists_assumptions_without_reasoning(tmp_path):
    _, path, _ = build(tmp_path, None, lambda a: a.reasons.update(growth="Device demand."))
    text = [str(c.value) for row in load_workbook(path)["Summary"].iter_rows() for c in row if c.value]
    assert "No reasoning yet: SG&A" in text
    assert "No reasoning yet: Revenue growth" not in text


def test_workbook_matches_with_minority_interests(tmp_path):
    raw = json.loads((Path(__file__).parent / "fixtures" / "companies.json").read_text())["wmt"]
    history = build_history(raw)
    a, m = default_assumptions(history), MarketInputs(.05, .7, .045, .05, .1, .03, 100, current_shares(history))
    path = tmp_path / "wmt.xlsx"
    cells = export(history, a, m, TODAY, path)
    at = recalculate(path)
    assert history.lines["minority_interest"][2026].amount > 6000
    assert at("DCF", cells["per_share"]) == pytest.approx(value(project(history, a), history, a, m, TODAY).per_share, abs=.01)
    assert at("Checks", cells["status"]) == "PASS"
