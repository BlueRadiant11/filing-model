"""Write the model to Excel with live formulas.

Assumptions and Model share columns: B is the last reported year, C to G are the five
projected years. Blue cells are inputs; black cells are formulas.
"""

from datetime import date

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from filing_model import lines as L
from filing_model import book_value
from filing_model.comps import US_TAX, columns
from filing_model.data import ALL_LINES
from filing_model.engine import ASSETS, LIABILITIES
from filing_model.peers import BALANCES, FLOWS
from filing_model.valuation import GRID_STEPS

COLUMNS = "CDEFG"
BLUE, GREEN = Font(color="0000FF"), Font(color="006100")
BOLD, TITLE = Font(bold=True), Font(bold=True, size=14)
HEADER = PatternFill("solid", fgColor="1F3864")
INPUT = PatternFill("solid", fgColor="FFF9E5")
MONEY, PERCENT, DAYS, PRICE = "#,##0.0;(#,##0.0);-", "0.0%", "0.0", "$#,##0.00"

YEARLY = [  # field, name, format
    ("growth", "Revenue growth", PERCENT),
    ("cost_of_sales_pct", "Cost of sales", PERCENT),
    ("rnd_pct", "R&D", PERCENT),
    ("sga_pct", "SG&A", PERCENT),
    ("other_operating_pct", "Other operating costs", PERCENT),
    ("da_pct", "D&A", PERCENT),
    ("stock_comp_pct", "Stock compensation", PERCENT),
    ("capex_pct", "Capex", PERCENT),
    ("tax_rate", "Tax rate", PERCENT),
    ("receivable_days", "Receivable days", DAYS),
    ("inventory_days", "Inventory days", DAYS),
    ("payable_days", "Payable days", DAYS),
    ("dividends", "Dividends ($M)", MONEY),
    ("buybacks", "Buybacks ($M)", MONEY),
    ("net_borrowing", "Net borrowing ($M)", MONEY),
]
SINGLE = [
    ("interest_rate", "Interest rate on debt", "0.00%"),
    ("cash_yield", "Yield on cash", "0.00%"),
    ("risk_free", "Risk-free rate", "0.00%"),
    ("beta", "Beta", "0.00"),
    ("equity_premium", "Equity risk premium", "0.00%"),
    ("cost_of_debt", "Cost of debt, before tax", "0.00%"),
    ("debt_weight", "Target debt weight", PERCENT),
    ("terminal_growth", "Terminal growth", PERCENT),
    ("share_price", "Share price", PRICE),
    ("shares", "Shares, actual plus dilution (M)", "#,##0.0"),
]
SALE = [
    ("revenue", "Its revenue ($M)", MONEY),
    ("operating_profit", "Its operating profit ($M)", MONEY),
    ("da", "Its D&A ($M)", MONEY),
    ("proceeds_after_tax", "Cash proceeds after tax ($M)", MONEY),
    ("close_year", "Fiscal year it closes", "0"),
]
MODEL_SECTIONS = [
    ("Income statement", [
        ("revenue", "Revenue"), ("cost_of_sales", "Cost of sales"), ("gross_profit", "Gross profit"),
        ("rnd", "R&D"), ("sga", "SG&A"), ("other_operating", "Other operating costs"),
        ("operating_income", "Operating income"), ("net_interest", "Net interest"),
        ("pretax_income", "Pre-tax income"), ("tax", "Tax"), ("net_income", "Net income")]),
    ("Cash flow", [
        ("da", "D&A"), ("stock_comp", "Stock compensation"),
        ("working_capital_change", "Working capital change"),
        ("operating_cash_flow", "Operating cash flow"), ("capex", "Capex"),
        ("sale_proceeds", "Proceeds from business sold"),
        ("investing_cash_flow", "Investing cash flow"), ("net_borrowing", "Net borrowing"),
        ("dividends", "Dividends"), ("buybacks", "Buybacks"),
        ("financing_cash_flow", "Financing cash flow"), ("change_in_cash", "Change in cash")]),
    ("Balance sheet", [
        ("cash", "Cash"), ("short_term_investments", "Short-term investments"),
        ("receivables", "Receivables"), ("inventory", "Inventory"),
        ("held_for_sale_assets", "Assets held for sale"),
        ("other_current_assets", "Other current assets"),
        ("long_term_investments", "Long-term marketable securities"),
        ("fixed_assets", "PP&E and intangibles"), ("goodwill", "Goodwill"),
        ("other_noncurrent_assets", "Other long-term assets"), ("total_assets", "Total assets"),
        ("payables", "Payables"), ("debt", "Debt"),
        ("held_for_sale_liabilities", "Liabilities held for sale"),
        ("other_current_liabilities", "Other current liabilities"),
        ("other_noncurrent_liabilities", "Other long-term liabilities"),
        ("minority_interest", "Minority interests"), ("equity", "Equity"),
        ("total_liabilities_and_equity", "Total liabilities and equity"),
        ("sale_gain", "Memo: gain on business sold")]),
]
MODEL_LINES = [line for _, group in MODEL_SECTIONS for line, _ in group]
TOTALS = {"gross_profit", "operating_income", "net_income", "operating_cash_flow",
          "investing_cash_flow", "financing_cash_flow", "change_in_cash", "total_assets",
          "total_liabilities_and_equity"}
NAMES = {"rnd": "R&D", "sga": "SG&A", "da": "D&A", "ppe": "PP&E", "fx_on_cash": "FX effect on cash",
         "long_term_investments": "Long-term marketable securities"}


def _name(line):
    return NAMES.get(line, line.replace("_", " ").capitalize())


def _header(sheet, values):
    sheet.append(values)
    for cell in sheet[sheet.max_row]:
        cell.font, cell.fill = Font(bold=True, color="FFFFFF"), HEADER


def _widths(sheet, first, rest=12, last=None):
    sheet.column_dimensions["A"].width = first
    for i in range(2, sheet.max_column + 1):
        sheet.column_dimensions[get_column_letter(i)].width = rest
    if last:
        sheet.column_dimensions[last[0]].width = last[1]


def _historicals(book, history, cells, shown=ALL_LINES):
    sheet = book.create_sheet("Historicals")
    _header(sheet, ["$ millions, as filed", *[f"FY{y}" for y in history.years], "Filed label"])
    totals = {total for _, _, total in L.SECTIONS}
    for line in shown:
        by_year = history.lines[line]
        newest = by_year.get(history.years[-1])
        sheet.append([_name(line), *[by_year[y].amount if y in by_year else None for y in history.years],
                      newest.label if newest else ""])
        row = sheet.max_row
        for i, year in enumerate(history.years, start=2):
            cell = sheet.cell(row, i)
            cells["history", line, year] = cell.coordinate
            cell.number_format = MONEY
            if year in by_year:
                value = by_year[year]
                if value.url.startswith("http"):
                    cell.hyperlink = value.url
                cell.font = Font(color="C00000" if value.manual else "000000", bold=line in totals)
        sheet.cell(row, 1).font = Font(bold=line in totals)
    sheet.append([])
    sheet.append(["Click a number to open its 10-K. Red numbers were typed in by hand."])
    sheet.freeze_panes = "B2"
    _widths(sheet, 34, 12, (get_column_letter(len(history.years) + 2), 70))


def _assumptions(book, history, a, market, today, cells):
    sheet = book.create_sheet("Assumptions")
    year = history.years[-1]
    past = lambda line, y=year: f"Historicals!{cells['history', line, y]}"
    _header(sheet, ["Assumption", f"FY{year} actual", *[f"FY{year + n}" for n in range(1, 6)], "Reasoning"])
    revenue = past("revenue")
    actual = {f"{line}_pct": f"={past(line)}/{revenue}" for line in
              ("cost_of_sales", "rnd", "sga", "other_operating", "da", "stock_comp")}
    actual |= {
        "capex_pct": f"=-{past('capex')}/{revenue}",
        "tax_rate": f"=IF({past('pretax_income')}=0,0,{past('tax')}/{past('pretax_income')})",
        "receivable_days": f"={past('receivables')}/{revenue}*365",
        "inventory_days": f"=IF({past('cost_of_sales')}=0,0,{past('inventory')}/{past('cost_of_sales')}*365)",
        "payable_days": f"=IF({past('cost_of_sales')}=0,0,{past('payables')}/{past('cost_of_sales')}*365)",
        "dividends": f"=-{past('dividends')}", "buybacks": f"=-{past('buybacks')}",
        "net_borrowing": f"={past('net_borrowing')}",
    }
    if len(history.years) > 1:
        actual["growth"] = f"={revenue}/{past('revenue', history.years[-2])}-1"

    def style(cell, fmt):
        cell.font, cell.fill, cell.number_format = BLUE, INPUT, fmt

    for field, name, fmt in YEARLY:
        sheet.append([name, actual.get(field), *getattr(a, field), a.reasons.get(field, "")])
        row = sheet.max_row
        sheet.cell(row, 2).number_format = fmt
        for n, column in enumerate(COLUMNS, start=1):
            style(sheet[f"{column}{row}"], fmt)
            cells["input", field, year + n] = f"{column}{row}"
    sheet.append([])
    _header(sheet, ["Whole forecast", "", "Input"])
    for field, name, fmt in SINGLE:
        amount = getattr(a, field) if hasattr(a, field) else getattr(market, field)
        sheet.append([name, None, amount, None, None, None, None, a.reasons.get(field, "")])
        cells["input", field] = f"C{sheet.max_row}"
        style(sheet[cells["input", field]], fmt)
    sheet.append(["Valuation date", None, today])
    cells["input", "today"] = f"C{sheet.max_row}"
    style(sheet[cells["input", "today"]], "yyyy-mm-dd")
    sheet.append([])
    _header(sheet, ["Business being sold", "", "Input"])
    for field, name, fmt in SALE:
        sheet.append([name, None, getattr(a.sale, field) if a.sale else 0, None, None, None, None,
                      a.reasons.get("sale", "") if field == "revenue" else ""])
        cells["input", "sale", field] = f"C{sheet.max_row}"
        style(sheet[cells["input", "sale", field]], fmt)
    sheet.append(["Profit and D&A only shaped the starting percentages above. If you change them, "
                  "revisit those percentages."])
    sheet.freeze_panes = "B2"
    _widths(sheet, 34, 12, ("H", 80))
    for row in sheet.iter_rows(min_row=2, min_col=8, max_col=8):
        row[0].alignment = Alignment(wrap_text=True, vertical="top")


def _model(book, history, cells):
    sheet = book.create_sheet("Model")
    opening = history.years[-1]
    years = [opening + n for n in range(1, 6)]
    _header(sheet, ["$ millions", f"FY{opening} actual", *[f"FY{y}" for y in years]])
    for section, group in MODEL_SECTIONS:
        sheet.append([section])
        sheet.cell(sheet.max_row, 1).font = BOLD
        for line, name in group:
            sheet.append([name])
            for column, year in zip("B" + COLUMNS, [opening, *years]):
                cells[line, year] = f"{column}{sheet.max_row}"
        sheet.append([])

    past = lambda line: f"Historicals!{cells['history', line, opening]}"
    sold = lambda field: "Assumptions!$C$" + cells["input", "sale", field][1:]
    single = lambda field: "Assumptions!$C$" + cells["input", field][1:]

    # Last reported year, regrouped the way the model projects it.
    reported = {line: "=" + past(line) for line in MODEL_LINES if line in ALL_LINES}
    reported |= {"gross_profit": f"={past('revenue')}-{past('cost_of_sales')}",
                 "fixed_assets": f"={past('ppe')}+{past('intangibles')}",
                 "debt": f"={past('short_term_debt')}+{past('long_term_debt')}"}
    total = lambda group, year: "+".join(cells[line, year] for line in group)

    for year in [opening, *years]:
        now = lambda line: cells[line, year]
        if year == opening:
            formulas = dict(reported)
        else:
            was = lambda line: cells[line, year - 1]
            given = lambda field: "Assumptions!" + cells["input", field, year]
            closing = f"{sold('close_year')}={year}"
            formulas = {
                "revenue": f"=({was('revenue')}-IF({closing},{sold('revenue')},0))*(1+{given('growth')})",
                **{line: f"={now('revenue')}*{given(line + '_pct')}" for line in
                   ("cost_of_sales", "rnd", "sga", "other_operating", "stock_comp")},
                "da": f"=MIN({now('revenue')}*{given('da_pct')},{was('fixed_assets')}-{now('capex')})",
                "gross_profit": f"={now('revenue')}-{now('cost_of_sales')}",
                "operating_income": f"={now('gross_profit')}-{now('rnd')}-{now('sga')}-{now('other_operating')}",
                "net_interest": f"=({was('cash')}+{was('short_term_investments')}+{was('long_term_investments')})*{single('cash_yield')}"
                                f"-{was('debt')}*{single('interest_rate')}",
                "pretax_income": f"={now('operating_income')}+{now('net_interest')}",
                "tax": f"=MAX(0,{now('pretax_income')})*{given('tax_rate')}",
                "net_income": f"={now('pretax_income')}-{now('tax')}",
                "receivables": f"={now('revenue')}*{given('receivable_days')}/365",
                "inventory": f"={now('cost_of_sales')}*{given('inventory_days')}/365",
                "payables": f"={now('cost_of_sales')}*{given('payable_days')}/365",
                "working_capital_change":
                    f"=({was('receivables')}-{now('receivables')})+({was('inventory')}-{now('inventory')})"
                    f"-({was('payables')}-{now('payables')})",
                "operating_cash_flow": f"={total(('net_income', 'da', 'stock_comp', 'working_capital_change'), year)}",
                "capex": f"=-{now('revenue')}*{given('capex_pct')}",
                "sale_proceeds": f"=IF({closing},{sold('proceeds_after_tax')},0)",
                "investing_cash_flow": f"={now('capex')}+{now('sale_proceeds')}",
                "net_borrowing": f"={given('net_borrowing')}",
                "dividends": f"=-{given('dividends')}",
                "buybacks": f"=-{given('buybacks')}",
                "financing_cash_flow": f"={total(('net_borrowing', 'dividends', 'buybacks'), year)}",
                "change_in_cash": f"={total(('operating_cash_flow', 'investing_cash_flow', 'financing_cash_flow'), year)}",
                "cash": f"={was('cash')}+{now('change_in_cash')}",
                "fixed_assets": f"={was('fixed_assets')}-{now('capex')}-{now('da')}",
                "debt": f"={was('debt')}+{now('net_borrowing')}",
                "sale_gain": f"=IF({closing},{now('sale_proceeds')}-({was('held_for_sale_assets')}"
                             f"-{was('held_for_sale_liabilities')}),0)",
                "equity": f"={was('equity')}+{total(('net_income', 'stock_comp', 'dividends', 'buybacks', 'sale_gain'), year)}",
                **{line: f"=IF({closing},0,{was(line)})" for line in
                   ("held_for_sale_assets", "held_for_sale_liabilities")},
                **{line: f"={was(line)}" for line in
                   ("short_term_investments", "long_term_investments", "other_current_assets", "goodwill", "other_noncurrent_assets",
                    "minority_interest", "other_current_liabilities", "other_noncurrent_liabilities")},
            }
        formulas["total_assets"] = f"={total(ASSETS, year)}"
        formulas["total_liabilities_and_equity"] = f"={total((*LIABILITIES, 'equity'), year)}"
        for line, formula in formulas.items():
            cell = sheet[cells[line, year]]
            cell.value, cell.number_format = formula, MONEY
            cell.font = Font(bold=line in TOTALS)
    for line in TOTALS:
        sheet["A" + cells[line, opening][1:]].font = BOLD
    sheet.freeze_panes = "B2"
    _widths(sheet, 34, 13)


def _dcf(book, history, cells):
    sheet = book.create_sheet("DCF")
    opening = history.years[-1]
    years = [opening + n for n in range(1, 6)]
    model = lambda line, year: "Model!" + cells[line, year]
    single = lambda field: "Assumptions!" + cells["input", field]
    sold = lambda field: "Assumptions!" + cells["input", "sale", field]

    def add(key, name, formula, fmt=MONEY, bold=False):
        sheet.append([name, formula])
        cell = sheet.cell(sheet.max_row, 2)
        cell.number_format, cell.font = fmt, Font(bold=bold)
        sheet.cell(sheet.max_row, 1).font = Font(bold=bold)
        cells[key] = cell.coordinate

    _header(sheet, ["Free cash flow, $ millions", *[f"FY{y}" for y in years]])
    first = 2
    tax = lambda year: "Assumptions!" + cells["input", "tax_rate", year]
    for name, build in (
            ("Operating income after tax", lambda y: f"={model('operating_income', y)}*(1-{tax(y)})"),
            ("D&A", lambda y: f"={model('da', y)}"),
            ("Capex", lambda y: f"={model('capex', y)}"),
            ("Working capital change", lambda y: f"={model('working_capital_change', y)}")):
        sheet.append([name, *[build(y) for y in years]])
    last = sheet.max_row
    sheet.append(["Free cash flow", *[f"=SUM({c}{first}:{c}{last})" for c in "BCDEF"]])
    flow = sheet.max_row
    for row in sheet.iter_rows(min_row=first, max_row=flow, min_col=2):
        for cell in row:
            cell.number_format = MONEY
    for cell in sheet[flow]:
        cell.font = BOLD
    sheet.append(["Stock compensation is not added back, and operating leases are not counted as debt."])
    sheet.append([])

    _header(sheet, ["Discount rate", ""])
    add("cost_of_equity", "Cost of equity",
        f"={single('risk_free')}+{single('beta')}*{single('equity_premium')}", "0.00%")
    add("wacc", "WACC", f"=(1-{single('debt_weight')})*{cells['cost_of_equity']}+{single('debt_weight')}"
                        f"*{single('cost_of_debt')}*(1-{tax(years[-1])})", "0.00%", True)
    sheet.append([])

    flows = [f"${c}${flow}" for c in "BCDEF"]
    ending = lambda rate, growth: f"{flows[-1]}*(1+{growth})/({rate}-{growth})/(1+{rate})^5"
    present = lambda rate: "+".join(f"{f}/(1+{rate})^{n}" for n, f in enumerate(flows, start=1))
    rate, growth = f"${cells['wacc'][0]}${cells['wacc'][1:]}", single("terminal_growth")

    _header(sheet, ["Value, $ millions", ""])
    add("present", "Five years of cash flow, discounted", f"={present(rate)}")
    add("terminal", "Terminal value, discounted", f"={ending(rate, growth)}")
    add("enterprise_value", "Enterprise value at the last fiscal year end",
        f"={cells['present']}+{cells['terminal']}", MONEY, True)
    add("terminal_share", "Share of value from the terminal value",
        f"={cells['terminal']}/{cells['enterprise_value']}", PERCENT)
    add("net_cash", "Cash and investments less debt and minority interests",
        f"={model('cash', opening)}+{model('short_term_investments', opening)}"
        f"+{model('long_term_investments', opening)}-{model('debt', opening)}"
        f"-{model('minority_interest', opening)}")
    closes = lambda r: (f"IF({sold('close_year')}>0,{sold('proceeds_after_tax')}"
                        f"/(1+{r})^({sold('close_year')}-{years[0]}),0)")
    add("proceeds", "Business sold: proceeds, discounted", f"={closes(rate)}")
    end = date.fromisoformat(history.fiscal_year_ends[opening])
    add("roll", "Growth from fiscal year end to today, at the cost of equity",
        f"=(1+{cells['cost_of_equity']})^(({single('today')}-DATE({end.year},{end.month},{end.day}))/365)", "0.0000")
    add("equity_value", "Equity value today",
        f"=({cells['enterprise_value']}+{cells['net_cash']}+{cells['proceeds']})*{cells['roll']}", MONEY, True)
    add("per_share", "Value per share", f"={cells['equity_value']}/{single('shares')}", PRICE, True)
    add("upside", "Against the share price",
        f'=IF({single("share_price")}>0,{cells["per_share"]}/{single("share_price")}-1,"")', PERCENT)
    sheet.append([])

    _header(sheet, ["Value per share: WACC down, terminal growth across", *[""] * 5])
    sheet.append([None, *[f"={growth}{step:+}" for step in GRID_STEPS]])
    top = sheet.max_row
    fixed = lambda key: f"${cells[key][0]}${cells[key][1:]}"
    for i, step in enumerate(GRID_STEPS):
        row = top + 1 + i
        sheet.cell(row, 1, f"={rate}{step:+}").number_format = "0.00%"
        for j, column in enumerate("BCDEF"):
            r, g = f"$A{row}", f"{column}${top}"
            cell = sheet[f"{column}{row}"]
            cell.value = (f'=IF({g}>={r},"",({present(r)}+{ending(r, g)}+{fixed("net_cash")}+{closes(r)})'
                          f'*{fixed("roll")}/{single("shares")})')
            cell.number_format, cell.font = PRICE, Font(bold=step == 0 and j == 2)
            cells["grid", i, j] = cell.coordinate
    for cell in sheet[top]:
        cell.number_format, cell.font = "0.00%", BOLD
    _widths(sheet, 56, 13)


def _checks(book, history, cells):
    sheet = book.create_sheet("Checks")
    opening = history.years[-1]
    years = [opening + n for n in range(1, 6)]
    _header(sheet, ["Both rows must be zero", *[f"FY{y}" for y in years]])
    m = lambda line, year: "Model!" + cells[line, year]
    sheet.append(["Assets less liabilities and equity",
                  *[f"=ROUND({m('total_assets', y)}-{m('total_liabilities_and_equity', y)},3)" for y in years]])
    sheet.append(["Cash against the cash flow statement",
                  *[f"=ROUND({m('cash', y)}-{m('cash', y - 1)}-{m('change_in_cash', y)},3)" for y in years]])
    sheet.append(["Status", '=IF(SUMPRODUCT(ABS(B2:F3))=0,"PASS","FAIL")'])
    cells["status"] = "B4"
    sheet["A4"].font = sheet["B4"].font = BOLD
    _widths(sheet, 40, 12)


def _summary(book, history, a, cells):
    sheet = book["Summary"]
    sheet.append([f"{history.name} ({history.ticker})"])
    sheet["A1"].font = TITLE
    sheet.append([f"Built from 10-Ks through FY{history.years[-1]}. $ millions unless noted."])
    sheet.append([])
    for name, ref, fmt in (
            ("Value per share", f"=DCF!{cells['per_share']}", PRICE),
            ("Share price", f"=Assumptions!{cells['input', 'share_price']}", PRICE),
            ("Value against price", f"=DCF!{cells['upside']}", PERCENT),
            ("WACC", f"=DCF!{cells['wacc']}", "0.00%"),
            ("Terminal growth", f"=Assumptions!{cells['input', 'terminal_growth']}", PERCENT),
            ("Share of value from the terminal value", f"=DCF!{cells['terminal_share']}", PERCENT),
            ("Model checks", f"=Checks!{cells['status']}", "General")):
        sheet.append([name, ref])
        sheet.cell(sheet.max_row, 2).number_format = fmt
        sheet.cell(sheet.max_row, 2).font = BOLD
    sheet.append([])
    needed = [(f, n) for f, n, _ in YEARLY] + [(f, n) for f, n, _ in SINGLE if f not in ("share_price", "shares")]
    if a.sale:
        needed.append(("sale", "Business being sold"))
    for field, name in needed:
        if not a.reasons.get(field, "").strip():
            sheet.append([f"No reasoning yet: {name}"])
            sheet.cell(sheet.max_row, 1).font = Font(color="C00000")
    sheet.append([])
    sheet.append(["Blue cells on the Assumptions sheet are inputs. Everything else is a formula or a filed number."])
    _widths(sheet, 44, 14)


def _peers(book, comps, cells):
    """The filed pieces behind every company's last twelve months."""
    sheet = book.create_sheet("Peers")
    _header(sheet, ["$ millions", "Company", "10-K year", "+ this year so far", "- same period last year",
                    "Last twelve months"])

    def piece(cell, value):
        cell.value, cell.number_format = value.amount, MONEY
        if value.url.startswith("http"):
            cell.hyperlink = value.url
        cell.font = Font(color="000000")

    for company, inputs, _ in [comps.subject, *comps.peers]:
        sheet.append([f"{company.name}, twelve months to {company.as_of}"])
        sheet.cell(sheet.max_row, 1).font = BOLD
        rows = [(line, _name(line), company.flows[line]) for line in FLOWS]
        rows.append(("prior_revenue", "Revenue, twelve months before", company.prior_revenue))
        for line, name, pieces in rows:
            sheet.append([name, company.ticker])
            row = sheet.max_row
            for column, value in zip("CDE", pieces):
                piece(sheet[f"{column}{row}"], value)
            sheet[f"F{row}"] = f"=C{row}+D{row}-E{row}"
            sheet[f"F{row}"].number_format = MONEY
            cells["peer", company.ticker, line] = f"F{row}"
        for line in BALANCES:
            sheet.append([f"{_name(line)}, latest", company.ticker])
            piece(sheet[f"F{sheet.max_row}"], company.balances[line])
            cells["peer", company.ticker, line] = f"F{sheet.max_row}"
        split = ", adjusted for later splits" if inputs.split != 1 else ""
        for key, name, amount in (("cover_shares", f"Shares on the newest cover{split} (M)", company.cover_shares * inputs.split),
                                  ("dilution", f"Options and awards{split} (M)", company.dilution * inputs.split)):
            sheet.append([name, company.ticker, None, None, None, amount])
            sheet[f"F{sheet.max_row}"].number_format = "#,##0.0"
            cells["peer", company.ticker, key] = f"F{sheet.max_row}"
        sheet.append([])
    sheet.append(["Click a number to open its filing."])
    sheet.freeze_panes = "C2"
    _widths(sheet, 44, 20)


def _comps_columns(book_kind):
    multiples, quality = columns(book_kind)
    return [("price", "Price", PRICE), ("forward_eps", "Forward EPS", PRICE),
            ("adjust_revenue", "Adjust revenue", MONEY), ("adjust_ebitda", "Adjust EBITDA", MONEY),
            ("adjust_net_income", "Adjust net income", MONEY),
            ("market_cap", "Market cap", MONEY), ("enterprise_value", "Enterprise value", MONEY),
            *[(k, n, PERCENT if k == "fcf_yield" else '0.0"x"') for k, n in multiples],
            *[(k, n, PERCENT) for k, n in quality]]


def _comps(book, history, comps, price_date, cells):
    kind = comps.subject[0].book
    COMPS_COLUMNS, MULTIPLES = _comps_columns(kind), columns(kind)[0]
    value_ref = f"=Valuation!{cells['per_share']}" if kind else f"=DCF!{cells['per_share']}"
    sheet = book.create_sheet("Comps")
    letter = {key: get_column_letter(i) for i, (key, _, _) in enumerate(COMPS_COLUMNS, start=2)}
    reason = get_column_letter(len(COMPS_COLUMNS) + 2)
    _header(sheet, [f"$ millions, prices on {price_date}", *[n for _, n, _ in COMPS_COLUMNS],
                    "Why it belongs, and sources"])

    def company_row(company, inputs):
        sheet.append([f"{company.name} ({company.ticker})"])
        row = sheet.max_row
        at = lambda key: f"{letter[key]}{row}"
        filed = lambda line: "Peers!" + cells["peer", company.ticker, line]
        meaningful = lambda top, bottom: f'=IFERROR(IF(AND({bottom}>0,{top}>0),({top})/({bottom}),"n/m"),"n/m")'
        net_debt = (f"{filed('short_term_debt')}+{filed('long_term_debt')}+{filed('minority_interest')}"
                    f"-{filed('cash')}-{filed('short_term_investments')}-{filed('long_term_investments')}")
        subject = company is comps.subject[0]
        values = {key: getattr(inputs, key) for key in ("price", "forward_eps", "adjust_revenue",
                                                        "adjust_ebitda", "adjust_net_income")}
        if subject:
            values["price"] = "=Assumptions!" + cells["input", "share_price"]
        cap, ev = at("market_cap"), at("enterprise_value")
        ebitda = f"({filed('operating_income')}+{filed('da')}+{at('adjust_ebitda')})"
        income = f"({filed('net_income')}+{at('adjust_net_income')})"
        sales = f"({filed('revenue')}+{at('adjust_revenue')})"
        cash = f"({filed('operating_cash_flow')}+{filed('capex')}-{filed('stock_comp')})"
        values |= {
            "market_cap": f'=IF(N({at("price")})>0,{at("price")}*({filed("cover_shares")}+{filed("dilution")}),"n/m")',
            "enterprise_value": f'=IFERROR({cap}+{net_debt},"n/m")',
            "ev_sales": meaningful(ev, sales), "ev_ebitda": meaningful(ev, ebitda),
            "pe": meaningful(cap, income), "forward_pe": meaningful(at("price"), at("forward_eps")),
            "fcf_yield": meaningful(cash, cap),
            "price_to_book": meaningful(cap, filed("equity")),
            "return_on_equity": f'=IF({filed("equity")}>0,{income}/{filed("equity")},"n/m")',
            "equity_to_assets": f"={filed('equity')}/{filed('total_assets')}",
            "growth": f"={filed('revenue')}/{filed('prior_revenue')}-1",
            "gross_margin": f"=1-{filed('cost_of_sales')}/{filed('revenue')}",
            "operating_margin": f"={filed('operating_income')}/{filed('revenue')}",
            "return_on_capital": f'=IF({net_debt}+{filed("equity")}>0,{filed("operating_income")}*(1-{US_TAX})'
                                 f'/({net_debt}+{filed("equity")}),"n/m")'}
        for key, _, fmt in COMPS_COLUMNS:
            cell = sheet[at(key)]
            cell.value, cell.number_format = values[key], fmt
            cells["comps", company.ticker, key] = at(key)
            if key in ("price", "forward_eps") or key.startswith("adjust"):
                cell.fill, cell.font = INPUT, Font(color="000000" if subject and key == "price" else "0000FF")
        sheet[f"{reason}{row}"] = inputs.reason
        return {"sales": sales, "ebitda": ebitda, "income": income, "cash": cash, "net_debt": net_debt,
                "equity": filed("equity"), "shares": f"({filed('cover_shares')}+{filed('dilution')})", "eps": at("forward_eps")}

    base = company_row(*comps.subject[:2])
    sheet.cell(sheet.max_row, 1).font = BOLD
    sheet.append([])
    first = sheet.max_row + 1
    for company, inputs, _ in comps.peers:
        company_row(company, inputs)
    last = sheet.max_row
    sheet.append([])
    for i, name in enumerate(("Peers, 25th percentile", "Peers, median", "Peers, 75th percentile")):
        sheet.append([name])
        row = sheet.max_row
        sheet.cell(row, 1).font = BOLD
        for key, _, fmt in COMPS_COLUMNS[7:]:
            block = f"{letter[key]}{first}:{letter[key]}{last}"
            cell = sheet[f"{letter[key]}{row}"]
            cell.value, cell.number_format, cell.font = f'=IFERROR(QUARTILE({block},{i + 1}),"n/m")', fmt, BOLD
            cells["quartile", key, i] = f"{letter[key]}{row}"
    sheet.append([])

    _header(sheet, [f"{history.ticker}: value per share if it traded like its peers", "Low", "Median", "High"])
    for key, name in MULTIPLES:
        sheet.append([name])
        for i, column in enumerate("BCD"):
            # A higher yield means a lower value, so that row reads the quartiles backwards.
            rate = cells["quartile", key, 2 - i if key == "fcf_yield" else i]
            basis = {"ev_sales": "sales", "ev_ebitda": "ebitda", "pe": "income", "forward_pe": "eps", "fcf_yield": "cash", "price_to_book": "equity"}[key]
            formula = {"ev_sales": f"({rate}*{base['sales']}-({base['net_debt']}))/{base['shares']}",
                       "ev_ebitda": f"({rate}*{base['ebitda']}-({base['net_debt']}))/{base['shares']}",
                       "pe": f"{rate}*{base['income']}/{base['shares']}",
                       "forward_pe": f"{rate}*{base['eps']}",
                       "price_to_book": f"{rate}*{base['equity']}/{base['shares']}",
                       "fcf_yield": f"{base['cash']}/{rate}/{base['shares']}"}[key]
            cell = sheet[f"{column}{sheet.max_row}"]
            cell.value = f'=IFERROR(IF({base[basis]}>0,{formula},"n/m"),"n/m")'
            cell.number_format = PRICE
            cells["implied", key, i] = cell.coordinate
    sheet.append(["Book value model, per share" if kind else "DCF value per share", None, value_ref])
    sheet.cell(sheet.max_row, 3).number_format = PRICE
    sheet.append(["Share price", None, f"=Assumptions!{cells['input', 'share_price']}"])
    sheet.cell(sheet.max_row, 3).number_format = PRICE
    sheet.append([])

    if not kind:
        _header(sheet, ["Is the DCF's terminal value reasonable?", "EV / EBITDA"])
        year = history.years[-1] + 5
        sheet.append(["Multiple the DCF assumes in year 5",
                      f"=DCF!{cells['terminal']}*(1+DCF!{cells['wacc']})^5"
                      f"/(Model!{cells['operating_income', year]}+Model!{cells['da', year]})"])
        cells["exit_multiple"] = f"B{sheet.max_row}"
        sheet.append(["Peer median today", f"={cells['quartile', 'ev_ebitda', 1]}"])
        for row in (sheet.max_row - 1, sheet.max_row):
            sheet.cell(row, 2).number_format = '0.0"x"'
        sheet.append([])
    sheet.append(["n/m: the multiple isn't meaningful because the figure is zero, negative or missing."
                  + ("" if kind else " Return on capital taxes every company at 21%.")])
    sheet.append(["Margins and growth are as filed, before the adjustments."])
    sheet.freeze_panes = "B2"
    _widths(sheet, 48, 13, (reason, 70))


# ---------- book value workbook: banks and insurers ----------

BOOK_LINES = ("revenue", "pretax_income", "tax", "net_income", "total_assets", "total_liabilities", "minority_interest",
              "equity", "dividends", "buybacks", "stock_issued", "basic_shares", "diluted_shares")
BOOK_YEARLY = [("roe", "Return on opening equity"), ("payout", "Paid out, share of net income")]
BOOK_SINGLE = [("terminal_roe", "Return on equity after year 5", PERCENT), ("risk_free", "Risk-free rate", "0.00%"),
               ("beta", "Beta", "0.00"), ("equity_premium", "Equity risk premium", "0.00%"),
               ("terminal_growth", "Terminal growth", PERCENT), ("share_price", "Share price", PRICE),
               ("shares", "Shares, actual plus dilution (M)", "#,##0.0")]


def _book_model(book, history, a, market, today, cells):
    opening = history.years[-1]
    years = [opening + n for n in range(1, 6)]
    sheet = book.create_sheet("Assumptions")
    _header(sheet, ["Assumption", f"FY{opening} actual", *[f"FY{y}" for y in years], "Reasoning"])

    def style(cell, fmt):
        cell.font, cell.fill, cell.number_format = BLUE, INPUT, fmt
    actual = {"roe": book_value.past_roe(history, opening), "payout": book_value.past_payout(history, opening)}
    for field, name in BOOK_YEARLY:
        sheet.append([name, actual[field], *getattr(a, field), a.reasons.get(field, "")])
        row = sheet.max_row
        sheet.cell(row, 2).number_format = PERCENT
        for column, year in zip(COLUMNS, years):
            style(sheet[f"{column}{row}"], PERCENT)
            cells["input", field, year] = f"Assumptions!{column}{row}"
    sheet.append([])
    _header(sheet, ["Whole forecast", "", "Input"])
    for field, name, fmt in BOOK_SINGLE:
        amount = getattr(a, field) if hasattr(a, field) else getattr(market, field)
        sheet.append([name, None, amount, None, None, None, None, a.reasons.get(field, "")])
        cells["input", field] = f"C{sheet.max_row}"
        style(sheet[f"C{sheet.max_row}"], fmt)
    sheet.append(["Valuation date", None, today])
    cells["input", "today"] = f"C{sheet.max_row}"
    style(sheet[f"C{sheet.max_row}"], "yyyy-mm-dd")
    _widths(sheet, 34, 12, ("H", 80))
    single = lambda field: f"Assumptions!$C${cells['input', field][1:]}"

    sheet = book.create_sheet("Valuation")
    _header(sheet, ["$ millions", f"FY{opening} actual", *[f"FY{y}" for y in years]])
    rows = {name: n for n, name in enumerate(("start", "income", "paid", "equity", "charge", "excess"), start=2)}
    for name in ("Equity at the start of the year", "Net income", "Paid out to shareholders", "Equity at the end of the year",
                 "What shareholders require (cost of equity)", "Profit above that"):
        sheet.append([name])
    sheet["B5"] = f"=Historicals!{cells['history', 'equity', opening]}"
    sheet["B5"].number_format = MONEY
    sheet.append([])
    first = 10  # where the discount rate lands
    coe = f"$B${first}"
    for column, before, year in zip(COLUMNS, "BCDEF", years):
        given = lambda field: cells["input", field, year]
        for name, formula in (("start", f"={before}5"), ("income", f"={column}2*{given('roe')}"),
                              ("paid", f"=MAX(0,{column}3)*{given('payout')}"), ("equity", f"={column}2+{column}3-{column}4"),
                              ("charge", f"={column}2*{coe}"), ("excess", f"={column}3-{column}6")):
            cell = sheet[f"{column}{rows[name]}"]
            cell.value, cell.number_format = formula, MONEY
            cells["book", name, year] = cell.coordinate
    _header(sheet, ["Value, $ millions", ""])

    def add(key, name, formula, fmt=MONEY, bold=False):
        sheet.append([name, formula])
        cell = sheet.cell(sheet.max_row, 2)
        cell.number_format = fmt
        cell.font = sheet.cell(sheet.max_row, 1).font = Font(bold=bold)
        cells[key] = cell.coordinate
    growth, last = single("terminal_growth"), single("terminal_roe")
    spread = lambda row, r: "+".join(f"${c}${row}/(1+{r})^{n}" for n, c in enumerate(COLUMNS, start=1))
    excess = lambda r: "+".join(f"(${c}$3-{r}*${c}$2)/(1+{r})^{n}" for n, c in enumerate(COLUMNS, start=1))
    later = lambda r, g: f"$G$5*({last}-{r})/({r}-{g})/(1+{r})^5"
    add("cost_of_equity", "Cost of equity", f"={single('risk_free')}+{single('beta')}*{single('equity_premium')}", "0.00%")
    assert cells["cost_of_equity"] == f"B{first}"
    add("opening", "Book value at the last fiscal year end", "=B5")
    add("excess", "Five years of profit above the cost of equity, discounted", f"={excess(coe)}")
    add("later", "The same after year 5, discounted", f"={later(coe, growth)}")
    end = date.fromisoformat(history.fiscal_year_ends[opening])
    add("roll", "Growth from fiscal year end to today, at the cost of equity",
        f"=(1+{coe})^(({single('today')}-DATE({end.year},{end.month},{end.day}))/365)", "0.0000")
    add("equity_value", "Equity value today",
        f"=({cells['opening']}+{cells['excess']}+{cells['later']})*{cells['roll']}", MONEY, True)
    add("per_share", "Value per share", f"={cells['equity_value']}/{single('shares')}", PRICE, True)
    add("upside", "Against the share price", f'=IF({single("share_price")}>0,{cells["per_share"]}/{single("share_price")}-1,"")', PERCENT)
    sheet.append([])
    _header(sheet, ["The same value from dividends alone", ""])
    add("paid", "Five years of payouts, discounted", f"={spread(4, coe)}")
    add("final", "Payouts after year 5, discounted", f"=$G$5*({last}-{growth})/({coe}-{growth})/(1+{coe})^5")
    add("dividend_per_share", "Value per share",
        f"=({cells['paid']}+{cells['final']})*{cells['roll']}/{single('shares')}", PRICE, True)
    sheet.append([])
    _header(sheet, ["Value per share: cost of equity down, terminal growth across", *[""] * 5])
    sheet.append([None, *[f"={growth}{step:+}" for step in GRID_STEPS]])
    top = sheet.max_row
    for i, step in enumerate(GRID_STEPS):
        row = top + 1 + i
        sheet.cell(row, 1, f"={coe}{step:+}").number_format = "0.00%"
        for j, column in enumerate("BCDEF"):
            r, g = f"$A{row}", f"{column}${top}"
            roll = f"(1+{r})^(({single('today')}-DATE({end.year},{end.month},{end.day}))/365)"
            cell = sheet[f"{column}{row}"]
            cell.value = f'=IF({g}>={r},"",($B$5+{excess(r)}+{later(r, g)})*{roll}/{single("shares")})'
            cell.number_format, cell.font = PRICE, Font(bold=step == 0 and j == 2)
            cells["grid", i, j] = cell.coordinate
    for cell in sheet[top]:
        cell.number_format, cell.font = "0.00%", BOLD
    _widths(sheet, 58, 13)

    sheet = book.create_sheet("Checks")
    _header(sheet, ["Must be zero", ""])
    sheet.append(["Value from book value less value from dividends, per share",
                  f"=ROUND(Valuation!{cells['per_share']}-Valuation!{cells['dividend_per_share']},3)"])
    sheet.append(["Status", '=IF(B2=0,"PASS","FAIL")'])
    cells["status"] = "B3"
    sheet["A3"].font = sheet["B3"].font = BOLD
    _widths(sheet, 58, 12)


def _book_summary(book, history, a, cells):
    sheet = book["Summary"]
    sheet.append([f"{history.name} ({history.ticker})"])
    sheet["A1"].font = TITLE
    sheet.append([f"Built from 10-Ks through FY{history.years[-1]}. $ millions unless noted. {history.note}"])
    sheet.append([])
    for name, ref, fmt in (
            ("Value per share", f"=Valuation!{cells['per_share']}", PRICE),
            ("Share price", f"=Assumptions!{cells['input', 'share_price']}", PRICE),
            ("Value against price", f"=Valuation!{cells['upside']}", PERCENT),
            ("Cost of equity", f"=Valuation!{cells['cost_of_equity']}", "0.00%"),
            ("Terminal growth", f"=Assumptions!{cells['input', 'terminal_growth']}", PERCENT),
            ("Model checks", f"=Checks!{cells['status']}", "General")):
        sheet.append([name, ref])
        sheet.cell(sheet.max_row, 2).number_format = fmt
        sheet.cell(sheet.max_row, 2).font = BOLD
    sheet.append([])
    for field, name in [*BOOK_YEARLY, *[(f, n) for f, n, _ in BOOK_SINGLE if f not in ("share_price", "shares")]]:
        if not a.reasons.get(field, "").strip():
            sheet.append([f"No reasoning yet: {name}"])
            sheet.cell(sheet.max_row, 1).font = Font(color="C00000")
    _widths(sheet, 44, 14)


def export_book(history, assumptions, market, today, path, comps=None, price_date=None):
    """The same as export(), for the book value model."""
    book, cells = Workbook(), {}
    book.active.title = "Summary"
    _historicals(book, history, cells, BOOK_LINES)
    _book_model(book, history, assumptions, market, today, cells)
    _book_summary(book, history, assumptions, cells)
    if comps:
        _peers(book, comps, cells)
        _comps(book, history, comps, price_date, cells)
        book.move_sheet("Comps", offset=-1)
    book.move_sheet("Historicals", offset=2)
    for sheet in book:
        sheet.sheet_view.showGridLines = False
    book.save(path)
    return cells


def export(history, assumptions, market, today, path, comps=None, price_date=None):
    """Write the workbook. Returns where each number landed, for the tests."""
    book, cells = Workbook(), {}
    book.active.title = "Summary"
    _historicals(book, history, cells)
    _assumptions(book, history, assumptions, market, today, cells)
    _model(book, history, cells)
    _dcf(book, history, cells)
    _checks(book, history, cells)
    _summary(book, history, assumptions, cells)
    if comps:
        _peers(book, comps, cells)
        _comps(book, history, comps, price_date, cells)
        book.move_sheet("Comps", offset=-1)
    book.move_sheet("Historicals", offset=2)
    book.move_sheet("Checks", offset=0)
    for sheet in book:
        sheet.sheet_view.showGridLines = False
    book.save(path)
    return cells
