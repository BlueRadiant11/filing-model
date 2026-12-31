import copy
import json
from pathlib import Path

import pytest

from filing_model import data
from filing_model.data import ALL_LINES, ModelError, build_history, check_company, check_subtotals
from filing_model.reader import READERS, Statement

RAW = json.loads((Path(__file__).parent / "fixtures" / "rmd.json").read_text())
YEARS = [2022, 2023, 2024, 2025, 2026]


@pytest.fixture
def raw():
    return copy.deepcopy(RAW)


def drop(raw, year, concept):
    """Remove one filed line from the 10-K for that fiscal year."""
    for filing in raw["filings"]:
        if filing["period"].startswith(str(year)):
            for rows in filing["statements"].values():
                rows[:] = [r for r in rows if r["concept"] != concept]


@pytest.mark.parametrize("line, expected", [
    ("revenue", 5653.443),
    ("operating_income", 1886.715),
    ("net_income", 1523.293),
    ("total_assets", 8965.950),
    ("operating_cash_flow", 1805.8),
    ("held_for_sale_assets", 457.386),
    ("held_for_sale_liabilities", 41.156),
])
def test_fy2026_matches_the_10k(raw, line, expected):
    assert build_history(raw).lines[line][2026].amount == pytest.approx(expected, abs=0.06)


def test_five_years_with_a_source_for_every_number(raw):
    history = build_history(raw)
    assert history.years == YEARS
    assert history.gaps == []
    for line in ALL_LINES:
        by_year = history.lines[line]
        assert sorted(by_year) == YEARS, line
        for value in by_year.values():
            assert value.accession
            assert value.url.startswith("https://www.sec.gov/")


def test_every_section_adds_up(raw):
    assert check_subtotals(build_history(raw)) == []


def test_a_missing_row_is_reported_and_the_gap_goes_in_other(raw):
    drop(raw, 2026, "us-gaap_InventoryNet")
    history = build_history(raw)
    assert history.lines["inventory"][2026].amount == 0
    assert ("Current assets", 2026) in [(name, year) for name, year, _ in history.unexplained]
    assert any("Current assets, FY2026" in p for p in check_subtotals(history))


def test_a_missing_total_is_a_gap_not_zero(raw):
    drop(raw, 2026, "us-gaap_WeightedAverageNumberOfDilutedSharesOutstanding")
    drop(raw, 2026, "us-gaap_WeightedAverageNumberOfSharesOutstandingBasic")
    drop(raw, 2026, "us-gaap_EarningsPerShareDiluted")
    history = build_history(raw)
    assert ("diluted_shares", 2026) in data.needed_gaps(history)


def test_optional_line_never_filed_is_zero(raw):
    history = build_history(raw)
    assert history.lines["buybacks"][2022].amount == 0
    assert history.lines["held_for_sale_assets"][2024].amount == 0


def test_newest_filing_wins_and_restatement_is_flagged(raw):
    history = build_history(raw)
    assert history.lines["sga"][2025].amount == pytest.approx(993.05, abs=0.01)
    assert any(r[0] == "sga" and r[1] == 2025 for r in history.restated)


def test_a_blocked_ticker_is_refused():
    with pytest.raises(ModelError, match="blocked"):
        check_company("tmdx", 1)
    with pytest.raises(ModelError, match="blocked"):
        check_company("OTHER", data.BLOCKED_CIK)
    check_company("RMD", 943819)


@pytest.mark.parametrize("sic, equity, assets, book", [
    ("6021", 300, 4000, True), ("6331", 30, 100, True), ("6324", 90, 300, False), ("6798", 5, 40, False),
    ("6211", 110, 1700, True), ("6211", 55, 160, False), ("3841", 5, 100, False), ("", 5, 10, False)])
def test_which_model_fits(sic, equity, assets, book):
    assert data.uses_book_value(sic, equity, assets) is book


def test_a_split_year_is_one_sentence(raw):
    newest = max(raw["filings"], key=lambda f: f["period"])
    newest["statements"]["income"] = []
    with pytest.raises(ModelError, match="full year of income"):
        build_history(raw)


def test_missing_email_says_how_to_fix_it(monkeypatch):
    monkeypatch.setattr(data, "load_dotenv", lambda *a, **k: None)
    monkeypatch.delenv("EDGAR_IDENTITY", raising=False)
    with pytest.raises(ModelError, match="EDGAR_IDENTITY"):
        data.require_identity()


def test_save_and_load(raw, tmp_path, monkeypatch):
    monkeypatch.setattr(data, "CACHE", tmp_path)
    assert data.load_saved("RMD") is None
    data.save_raw(raw)
    assert data.load_saved("rmd").lines["revenue"][2026].amount == pytest.approx(5653.443)


# ---------- filing styles other companies use ----------

def rows(day, *items):
    return [{"concept": "us-gaap_" + c, "label": c, "values": {day: v * 1e6}} for c, v in items]


def read(name, *items, tree=None):
    """tree: {row: (its total, weight)}"""
    filing = {"accession": "x", "url": "https://www.sec.gov/x"}
    given = rows("2025-12-31", *items)
    for row in given:
        total, weight = (tree or {}).get(row["label"], (None, None))
        row |= {"parent": total and "us-gaap_" + total, "weight": weight}
    out, notes = READERS[name](Statement(name, given, "2025-12-31", filing))
    return out, notes


def test_lone_nonoperating_line_counts_as_a_line():
    out, _ = read("income",
        ("Revenues", 100), ("CostOfRevenue", 40), ("GrossProfit", 60), ("OperatingIncomeLoss", 60),
        ("InterestExpenseNonoperating", -7), ("NonoperatingIncomeExpense", 2),
        ("IncomeLossFromContinuingOperationsBeforeIncomeTaxesExtraordinaryItemsNoncontrollingInterest", 55),
        ("IncomeTaxExpenseBenefit", 11), ("NetIncomeLoss", 44))
    assert out["net_interest"].amount == -7
    assert out["other_nonoperating"].amount == 2


def test_nested_breakdowns_are_not_double_counted():
    out, _ = read("balance",
        ("CashAndCashEquivalentsAtCarryingValue", 1000), ("InventoryRawMaterialsNetOfReserves", 300),
        ("InventoryFinishedGoodsNetOfReserves", 400), ("InventoryNet", 700), ("PrepaidExpenseCurrent", 500),
        ("AssetsCurrent", 2200), ("LandBuildingsAndImprovementsGross", 600), ("MachineryAndEquipmentGross", 900),
        ("PropertyPlantAndEquipmentGross", 1500), ("AccumulatedDepreciationPropertyPlantAndEquipment", 500),
        ("PropertyPlantAndEquipmentNet", 1000), ("OtherAssetsNoncurrent", 100), ("Assets", 3300))
    assert out["inventory"].amount == 700
    assert out["other_current_assets"].amount == 500
    assert out["ppe"].amount == 1000
    assert out["other_noncurrent_assets"].amount == 100


def test_opening_cash_row_and_split_depreciation():
    out, _ = read("cash_flow",
        ("CashCashEquivalentsRestrictedCashAndRestrictedCashEquivalents", 99), ("NetIncomeLoss", 50),
        ("Depreciation", 4), ("AdjustmentForAmortization", 6), ("OtherNoncashIncomeExpense", 1),
        ("IncreaseDecreaseInInventories", -2), ("NetCashProvidedByUsedInOperatingActivities", 59))
    assert out["da"].amount == 10
    assert out["working_capital_change"].amount == -2
    assert out["other_operating_cash"].amount == 1


def test_a_cost_filed_with_the_wrong_sign_is_corrected_only_if_one_row_explains_it():
    items = (("Revenues", 100), ("CostOfRevenue", 40), ("SellingGeneralAndAdministrativeExpense", 25), ("OperatingIncomeLoss", 35),
             ("IncomeTaxExpenseBenefit", 5), ("NetIncomeLoss", 30))
    up = "OperatingIncomeLoss"
    tree = {"Revenues": (up, 1.0), "CostOfRevenue": (up, 1.0), "SellingGeneralAndAdministrativeExpense": (up, -1.0),
            up: ("NetIncomeLoss", 1.0), "IncomeTaxExpenseBenefit": ("NetIncomeLoss", -1.0)}
    out, notes = read("income", *items, tree=tree)
    assert (out["cost_of_sales"].amount, out["sga"].amount, out["other_operating"].amount) == (40, 25, 0)
    assert notes == []


def test_a_sign_is_left_alone_when_two_rows_could_explain_the_gap():
    out, notes = read("cash_flow", ("NetIncomeLoss", 500), ("Depreciation", 100), ("ShareBasedCompensation", 100),
                      ("NetCashProvidedByUsedInOperatingActivities", 500))
    assert (out["da"].amount, out["stock_comp"].amount) == (100, 100)
    assert notes


def test_a_write_down_inside_sga_is_pulled_out():
    up, sga = "OperatingIncomeLoss", "SellingGeneralAndAdministrativeExpense"
    out, _ = read("income", ("Revenues", 100), ("CostOfRevenue", 40), ("SellingExpense", 10), ("GoodwillImpairmentLoss", 30),
                  (sga, 40), (up, 20), ("IncomeTaxExpenseBenefit", 5), ("NetIncomeLoss", 15),
                  tree={"Revenues": (up, 1.0), "CostOfRevenue": (up, -1.0), "SellingExpense": (sga, 1.0),
                        "GoodwillImpairmentLoss": (sga, 1.0), sga: (up, -1.0), up: ("NetIncomeLoss", 1.0),
                        "IncomeTaxExpenseBenefit": ("NetIncomeLoss", -1.0)})
    assert (out["sga"].amount, out["other_operating"].amount) == (10, 30)


def test_a_made_up_tag_is_read_by_its_printed_name():
    given = rows("2025-12-31", ("CashAndCashEquivalentsAtCarryingValue", 10), ("XyzSecurities", 30), ("AssetsCurrent", 40),
                 ("XyzHeldLonger", 25), ("Assets", 65))
    given[1]["label"], given[3]["label"] = "Marketable securities", "Marketable securities"
    out, _ = READERS["balance"](Statement("balance", given, "2025-12-31", {"accession": "x", "url": "u"}))
    assert out["short_term_investments"].amount == 30
    assert out["long_term_investments"].amount == 25


def test_shares_filed_in_millions_are_scaled(raw):
    expected = build_history(copy.deepcopy(raw)).lines["diluted_shares"][2026].amount
    for filing in raw["filings"]:
        for row in filing["statements"]["income"]:
            if "WeightedAverageNumberOf" in row["concept"]:
                row["values"] = {d: v / 1e6 for d, v in row["values"].items()}
    assert build_history(raw).lines["diluted_shares"][2026].amount == pytest.approx(expected)


def test_share_count_is_the_actual_count_plus_dilution(raw):
    history = build_history(raw)
    # 144.252 on the cover, plus 146.054 diluted less 145.523 basic
    assert data.current_shares(history) == pytest.approx(144.783, abs=.002)
    history.cover_shares = None
    assert data.current_shares(history) == pytest.approx(146.054)


def cover_row(shares, entity=None, kind=None, day="2026-01-31"):
    return {"numeric_value": shares * 1e6, "period_instant": day, "dim_dei_LegalEntityAxis": entity or float("nan"),
            "dim_us-gaap_StatementClassOfStockAxis": kind or float("nan")}


@pytest.mark.parametrize("rows_, total", [
    ([cover_row(1023), cover_row(127, "exc:ComEd"), cover_row(170, "exc:Peco")], 1023),        # Exelon and its utilities
    ([cover_row(155.5, kind="Common"), cover_row(163.2, kind="blk:FullyDilutedShares"), cover_row(7.6, kind="Units")], 163.1),
    ([cover_row(115.5, day="2026-09-30"), cover_row(109.0, day="2026-11-18")], 109.0),         # PTC gives two dates
    ([cover_row(5800, kind="ClassA"), cover_row(860, kind="ClassB"), cover_row(5450, kind="ClassC")], 12110),
    ([], None)])
def test_cover_page_share_counts(rows_, total):
    assert data.add_share_classes(rows_) == (total and pytest.approx(total))


def test_a_share_count_from_another_company_is_not_used():
    assert not data.usable_cover(1390, 2159)  # Berkshire's A and B
    assert not data.usable_cover(902, 673)    # Fifth Third after a merger
    assert data.usable_cover(144.3, 146.1)
