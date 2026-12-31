"""Turn assumptions into the table on screen and back. Percentages show as 9.9, not 0.099."""

from dataclasses import replace
from math import isclose

import pandas as pd

from filing_model.data import ModelError
from filing_model.export import PERCENT, YEARLY

SCALE = {field: 100 if fmt == PERCENT else 1 for field, _, fmt in YEARLY}
OF_REVENUE = {"cost_of_sales_pct", "rnd_pct", "sga_pct", "other_operating_pct", "da_pct",
              "stock_comp_pct", "capex_pct"}


def _row_name(field, name):
    if field in OF_REVENUE:
        return f"{name}, % of revenue"
    if SCALE[field] == 100:
        return f"{name}, %"
    return name.replace(" ($M)", ", $M")


ROW = {field: _row_name(field, name) for field, name, _ in YEARLY}


def projected_years(history):
    return [history.years[-1] + n for n in range(1, 6)]


def past_figure(history, field, year):
    """What the assumption actually was in a reported year, or None."""
    def at(line, y=year):
        value = history.lines[line].get(y)
        return value.amount if value else None

    def ratio(top, bottom, scale=1):
        return top / bottom * scale if top is not None and bottom else None

    revenue, cost = at("revenue"), at("cost_of_sales")
    if field == "growth":
        change = ratio(revenue, at("revenue", year - 1))
        return change - 1 if change is not None else None
    if field == "tax_rate":
        return ratio(at("tax"), at("pretax_income"))
    if field == "receivable_days":
        return ratio(at("receivables"), revenue, 365)
    if field in ("inventory_days", "payable_days"):
        return ratio(at("inventory" if field == "inventory_days" else "payables"), cost, 365)
    line = field.removesuffix("_pct")
    amount = at(line)
    if amount is not None and line in ("capex", "dividends", "buybacks"):
        amount = -amount  # outflows are negative in the filing, positive as assumptions
    return ratio(amount, revenue) if field.endswith("_pct") else amount


def to_table(history, assumptions):
    rows = {}
    for field, scale in SCALE.items():
        past = {f"FY{y}": past_figure(history, field, y) for y in history.years}
        ahead = {f"FY{y}": v for y, v in zip(projected_years(history), getattr(assumptions, field))}
        rows[ROW[field]] = {k: None if v is None else v * scale for k, v in {**past, **ahead}.items()}
    return pd.DataFrame.from_dict(rows, orient="index", dtype=float)


def from_table(table, assumptions, history):
    changes = {}
    for field, scale in SCALE.items():
        values = []
        for year in projected_years(history):
            value = table.loc[ROW[field], f"FY{year}"]
            if pd.isna(value):
                raise ModelError(f"{ROW[field]} is blank for FY{year}.")
            values.append(float(value) / scale)
        changes[field] = values
    return replace(assumptions, **changes)


def still_default(field, assumptions, default):
    now, start = getattr(assumptions, field), getattr(default, field)
    pairs = zip(now, start) if isinstance(now, list) else [(now, start)]
    return all(isclose(a, b, rel_tol=1e-9, abs_tol=1e-12) for a, b in pairs)
