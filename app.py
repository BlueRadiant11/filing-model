"""The interface. Run with: streamlit run app.py"""

import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date
from html import escape
from io import BytesIO

import pandas as pd
import streamlit as st

from filing_model import (book_value, comps, data, engine, export, find_peers, form, lines, peers, prices, store,
                          valuation)
from filing_model.data import ModelError

st.set_page_config(page_title="Filing Model", layout="wide")
st.markdown("""<style>
table.fin {width:100%; border-collapse:collapse; font-size:.88rem; font-variant-numeric:tabular-nums}
table.fin th, table.fin td {border:0; border-bottom:1px solid #ececec; padding:.28rem .6rem; text-align:right; white-space:nowrap}
table.fin th:first-child, table.fin td:first-child {text-align:left; width:30%}
table.fin tr.total td {font-weight:600; border-top:1px solid #999}
table.fin tr.section td {font-weight:600; color:#1F3864; padding-top:1rem}
table.fin a {color:inherit; text-decoration:none} table.fin a:hover {text-decoration:underline}
table.fin td.typed {color:#C00000} table.fin td.mid {background:#e8edf6; font-weight:600}
</style>""", unsafe_allow_html=True)

PEERS_WANTED = 6
READ_AT_ONCE = 3
CASH, DA = data.ALL_LINES.index("cash"), data.ALL_LINES.index("da")  # where each statement starts
SECTIONS = [("Income statement", data.ALL_LINES[:CASH]), ("Balance sheet", data.ALL_LINES[CASH:DA]),
            ("Cash flow", [x for x in data.ALL_LINES[DA:] if not x.endswith("_shares")]),
            ("Shares, millions", ["basic_shares", "diluted_shares"])]


def money(amount):
    text = f"{abs(amount):,.1f}"
    return f"({text})" if amount < 0 and text != "0.0" else text


def table(header, rows):
    """rows: (css class, [cells]); cells are already safe HTML."""
    head = "".join(f"<th>{h}</th>" for h in header)
    body = "".join(f'<tr class="{css}">' + "".join(c if c.startswith("<td") else f"<td>{c}</td>" for c in cells)
                   + "</tr>" for css, cells in rows)
    st.markdown(f'<table class="fin"><tr>{head}</tr>{body}</table>', unsafe_allow_html=True)


# ---------- company ----------

def open_company(ticker, refresh):
    if not re.fullmatch(r"[A-Z][A-Z.\-]{0,9}", ticker):
        raise ModelError("Type a ticker, such as AAPL.")
    history = None if refresh else data.load_saved(ticker)
    if history is None:
        with st.spinner(f"Reading {ticker}'s last five 10-Ks from the SEC"):
            history = data.fetch_history(ticker)
    return history


def look_up(history):
    """Price, beta and the Treasury yield. Blank where the feed has nothing."""
    with st.spinner(f"Looking up {history.ticker}'s share price"):
        return prices.market(history.ticker, history.filed)


def first_look(history):
    """Starting assumptions for a company that hasn't been opened before."""
    a = book_value.default_assumptions(history) if history.book else engine.default_assumptions(history)
    market, sources = valuation.default_market(history, look_up(history))
    a.reasons = sources
    return a, market, date.today()


def filed_cell(history, line, year, restated):
    value = history.lines[line].get(year)
    if value is None:
        return '<td class="typed">missing</td>'
    if value.manual:
        return f'<td class="typed" title="Typed by hand, 10-K page {escape(value.page)}">{money(value.amount)}</td>'
    parts = "; ".join(f"{label} {money(amount)}" for label, amount in value.components) or value.label
    mark = "†" if (line, year) in restated else ""
    return (f'<td title="{escape(parts, quote=True)}"><a href="{escape(value.url, quote=True)}" '
            f'target="_blank">{money(value.amount)}{mark}</a></td>')


def fill_gaps(history, saved_manual):
    """Ask for each missing number. Returns the ones that have both a value and a page."""
    needed = data.needed_gaps(history)
    unused = [f"{export._name(line)} (FY{year})" for line, year in history.gaps if (line, year) not in needed]
    if unused:
        st.caption("Not clear in the filings, but the model doesn't use them: " + ", ".join(unused) + ".")
    if not needed:
        return []
    names = [f"{export._name(line)} (FY{year})" for line, year in needed]
    st.error("The filings don't give a clear figure for: " + ", ".join(names)
             + ". Look each one up in the 10-K and enter the number and the page.")
    before = {(m["line"], m["year"]): m for m in saved_manual}
    manual = []
    for line, year in needed:
        old = before.get((line, year), {})
        left, right = st.columns(2)
        amount = left.number_input(f"{export._name(line)}, FY{year}, {"millions" if line.endswith("_shares") else "$M"}", value=old.get("amount"),
                                   key=f"{history.ticker}-gap-{line}-{year}")
        page = right.text_input("10-K page", value=old.get("page", ""),
                                key=f"{history.ticker}-page-{line}-{year}").strip()
        if amount is not None and page:
            manual.append({"line": line, "year": year, "amount": amount, "page": page})
            history.lines[line][year] = data.Value(amount, "typed by hand", history.fiscal_year_ends[year],
                                                   "", "", manual=True, page=page)
            history.gaps.remove((line, year))
    return manual


def company_screen(history):
    restated = {(line, year) for line, year, *_ in history.restated}
    st.caption("$ millions, as filed. Click a number to open its 10-K. Hover to see the filed line it came from."
               + (" † A newer 10-K changed this figure; the newest is shown." if restated else ""))
    totals = {total for _, _, total in lines.SECTIONS}
    for name, group in [("As filed", export.BOOK_LINES)] if history.book else SECTIONS:
        st.subheader(name)
        table(["", *[f"FY{y}" for y in history.years]],
              [("total" if line in totals else "", [escape(export._name(line)),
                *[filed_cell(history, line, y, restated) for y in history.years]]) for line in group])
    problems = [] if history.book else data.check_subtotals(history)
    if problems:
        st.warning("These sections don't add up to the filing's own totals:\n\n- " + "\n- ".join(problems))
    elif not history.gaps and not history.book:
        st.success("Every section adds up to the total in the filing.")


# ---------- assumptions ----------

def percent_input(column, name, value, key, step=.25):
    return column.number_input(f"{name}, %", value=round(value * 100, 6), step=step, format="%.2f", key=key) / 100


def price_inputs(history, market, today, columns, key):
    price = columns[0].number_input("Share price, $", value=market.share_price, min_value=.01, key=key("share_price"))
    today = columns[1].date_input("Date of that price", value=today, key=key("date"),
                                  min_value=date.fromisoformat(history.fiscal_year_ends[history.years[-1]]))
    latest = columns[2].button("Use today's price and rates", key=key("latest"),
                               help="Looks up the price, beta and Treasury yield again. Your other inputs stay.")
    return price, today, latest


def use_latest(history, a, market, version):
    prices.clear()
    fresh, sources = valuation.default_market(history, look_up(history))
    if fresh.share_price is None:
        st.error("The price feed didn't answer. Type the price in instead.")
        return
    a.reasons = sources | a.reasons
    keep = {f: getattr(market, f) for f in ("equity_premium", "cost_of_debt", "terminal_growth")}
    st.session_state.work = (a, replace(fresh, **keep), date.today())
    st.session_state.version = version + 1
    st.rerun()


def reasoning(history, a, start, wanted, is_default):
    diluted = history.lines["diluted_shares"][history.years[-1]].amount
    if history.cover_shares and not data.usable_cover(history.cover_shares, diluted):
        st.caption(f"The newest cover page shows {history.cover_shares:,.0f} million shares, far from the year's average of "
                   f"{diluted:,.0f} million. That usually means share classes worth different amounts, or a merger since "
                   "year end, so the model uses the year's average.")
    st.subheader("Your reasoning")
    st.caption("Export works without it, but the workbook lists every assumption you haven't explained.")
    reasons = dict(start.reasons)
    columns = st.columns(2)
    for i, (field, name) in enumerate(wanted):
        with columns[i % 2]:
            st.markdown(f"**{name}**" + (" :gray[default, not a view]" if is_default(field) else ""))
            reasons[field] = st.text_area(name, value=start.reasons.get(field, ""), height=80,
                                          label_visibility="collapsed", key=f"{history.ticker}-reason-{field}")
    a.reasons = {f: r for f, r in reasons.items() if r.strip()}


def book_assumptions_screen(history, start, market, today, version):
    ticker, years = history.ticker, form.projected_years(history)
    key = lambda name: f"{ticker}-{name}" + (f"-{version}" if version else "")
    default = book_value.default_assumptions(history)
    st.subheader("Year by year")
    st.caption("Left: what the company reported. Right: your inputs, which start as the average of the last three "
               "years. That's a default, not a view. What isn't paid out stays in the business and grows book value.")
    percent_of = lambda f, y: {"roe": book_value.past_roe, "payout": book_value.past_payout}[f](history, y)
    source = pd.DataFrame.from_dict(
        {name: {**{f"FY{y}": None if percent_of(f, y) is None else percent_of(f, y) * 100 for y in history.years},
                **{f"FY{y}": v * 100 for y, v in zip(years, getattr(start, f))}}
         for f, name in ((f, f"{n}, %") for f, n in export.BOOK_YEARLY)}, orient="index", dtype=float)
    edited = st.data_editor(source, key=key("table"), disabled=["_index", *[f"FY{y}" for y in history.years]],
                            column_config={c: st.column_config.NumberColumn(c, format="%.1f") for c in source.columns})
    if edited.isna().any(axis=1).any() and edited[[f"FY{y}" for y in years]].isna().any().any():
        raise ModelError("Fill in every projected year on the Assumptions screen.")
    values = [[float(v) / 100 for v in edited.loc[f"{n}, %", [f"FY{y}" for y in years]]] for _, n in export.BOOK_YEARLY]

    st.subheader("Rates and price")
    st.caption("Price, beta and the Treasury yield are looked up. Replace the rest with figures you can defend.")
    c = st.columns(4)
    risk_free = percent_input(c[0], "Risk-free rate", market.risk_free, key("risk_free"))
    beta = c[1].number_input("Beta", value=market.beta, step=.05, key=key("beta"))
    premium = percent_input(c[2], "Equity risk premium", market.equity_premium, key("equity_premium"))
    growth = percent_input(c[3], "Terminal growth", market.terminal_growth, key("terminal_growth"))
    c = st.columns(4)
    price, today, latest = price_inputs(history, market, today, c, key)
    terminal = percent_input(c[3], "Return on equity after year 5", start.terminal_roe, key("terminal_roe"), 1.0)
    a = book_value.BookAssumptions(*values, terminal)
    market = valuation.MarketInputs(risk_free, beta, premium, market.cost_of_debt, 0.0, growth, price,
                                    data.current_shares(history) * market.split, market.split)
    wanted = [*export.BOOK_YEARLY, *[(f, n) for f, n, _ in export.BOOK_SINGLE if f not in ("share_price", "shares")]]
    reasoning(history, a, start, wanted, lambda f: hasattr(a, f) and form.still_default(f, a, default))
    if latest:
        use_latest(history, a, market, version)
    if st.button("Reset the yearly numbers to the defaults", key=key("reset"), help="Your reasoning stays."):
        st.session_state.work = (replace(default, reasons=a.reasons), market, today)
        st.session_state.version = version + 1
        st.rerun()
    return a, market, today


def assumptions_screen(history, start, market, today, version):
    ticker, years = history.ticker, form.projected_years(history)
    # Changing the version gives every box a new key, which is how a reset clears them.
    key = lambda name: f"{ticker}-{name}" + (f"-{version}" if version else "")

    st.subheader("Business being sold")
    old = start.sale
    selling = st.toggle("The company is selling a business", value=old is not None, key=key("selling"))
    sale = None
    if selling:
        c = st.columns(5)
        box = lambda i, name, value: c[i].number_input(name, value=float(value), key=key(f"sale-{i}"))
        sale = engine.PendingSale(
            box(0, "Its revenue, $M", old.revenue if old else 0),
            box(1, "Its operating profit, $M", old.operating_profit if old else 0),
            box(2, "Its D&A, $M", old.da if old else 0),
            box(3, "Cash proceeds after tax, $M", old.proceeds_after_tax if old else 0),
            c[4].selectbox("Fiscal year it closes", years, key=key("sale-4"),
                           index=years.index(old.close_year) if old and old.close_year in years else 0))
    default = engine.default_assumptions(history, sale)
    plain = engine.default_assumptions(history)
    cost_fields = ("cost_of_sales_pct", "rnd_pct", "sga_pct", "other_operating_pct", "da_pct")

    st.subheader("Year by year")
    st.caption("Left: what the company reported. Right: your inputs. They start from last year's figures, with growth "
               "fading to 2.5%, capex and D&A settling at a level that supports it, one-off costs smoothed, and an "
               "unusual tax rate set to 21%. That's a default, not a view.")
    source = form.to_table(history, start)
    past = [f"FY{y}" for y in history.years]
    edited = st.data_editor(
        source, key=key("table"), disabled=["_index", *past], height=35 * (len(source) + 1) + 2,
        column_config={c: st.column_config.NumberColumn(c, format="%.1f")
                       for c in source.columns})
    a = replace(form.from_table(edited, start, history), sale=sale)
    reset = st.button("Reset the yearly numbers to the defaults", key=key("reset"),
                 help="Uses the business being sold, if there is one. Your reasoning stays.")
    if sale and (sale.revenue or sale.operating_profit) and all(form.still_default(f, a, plain) for f in cost_fields):
        st.warning("The cost percentages still include the business being sold. "
                   "Press reset above to take it out, or enter your own.")

    st.subheader("Rates and price")
    st.caption("Price, beta, the Treasury yield and the debt weight are looked up. The rest are placeholders. "
               "Replace them with figures you can defend.")
    c = st.columns(4)
    a.interest_rate = percent_input(c[0], "Interest rate on debt", start.interest_rate, key("interest_rate"))
    a.cash_yield = percent_input(c[1], "Yield on cash", start.cash_yield, key("cash_yield"))
    risk_free = percent_input(c[2], "Risk-free rate", market.risk_free, key("risk_free"))
    beta = c[3].number_input("Beta", value=market.beta, step=.05, key=key("beta"))
    c = st.columns(4)
    premium = percent_input(c[0], "Equity risk premium", market.equity_premium, key("equity_premium"))
    debt_cost = percent_input(c[1], "Cost of debt, before tax", market.cost_of_debt, key("cost_of_debt"))
    weight = percent_input(c[2], "Target debt weight", market.debt_weight, key("debt_weight"), 1.0)
    growth = percent_input(c[3], "Terminal growth", market.terminal_growth, key("terminal_growth"))
    c = st.columns(4)
    price, today, latest = price_inputs(history, market, today, c, key)
    market = valuation.MarketInputs(risk_free, beta, premium, debt_cost, weight, growth, price,
                                    data.current_shares(history) * market.split, market.split)

    wanted = [(f, form.ROW[f]) for f in form.ROW] + [
        (f, n) for f, n, _ in export.SINGLE if f not in ("share_price", "shares")]
    if sale:
        wanted.append(("sale", "Business being sold"))
    reasoning(history, a, start, wanted, lambda f: f in form.ROW and form.still_default(f, a, default))
    if latest:
        use_latest(history, a, market, version)
    if reset:
        fresh = replace(default, reasons=a.reasons, interest_rate=a.interest_rate, cash_yield=a.cash_yield)
        st.session_state.work = (fresh, market, today)
        st.session_state.version = version + 1
        st.rerun()
    return a, market, today


# ---------- model ----------

def failed_checks(projection):
    out = []
    for year, (balance, cash) in projection.checks.items():
        for name, gap in (("the balance sheet is", balance), ("cash is", cash)):
            if abs(gap) >= .001:
                out.append(f"FY{year}: {name} off by ${abs(gap):,.3f}M.")
    return out


def model_screen(history, projection, failures):
    if failures:
        st.error("Checks failed. " + " ".join(failures))
    else:
        st.success("Checks pass: the balance sheet balances and cash ties to the cash flow in every year.")
    for warning in projection.warnings:
        st.warning(warning)
    opening = projection.opening_year
    reported = {line: v[opening].amount for line, v in history.lines.items() if opening in v}
    reported["gross_profit"] = reported["revenue"] - reported["cost_of_sales"]
    st.caption("$ millions. The first column is the last reported year.")
    for name, group in export.MODEL_SECTIONS:
        st.subheader(name)
        rows = []
        for line, label in group:
            first = projection.lines[line].get(opening, reported.get(line))
            rows.append(("total" if line in export.TOTALS else "",
                         [escape(label), "" if first is None else money(first),
                          *[money(projection.lines[line][y]) for y in projection.years]]))
        table(["", f"FY{opening} actual", *[f"FY{y}" for y in projection.years]], rows)


# ---------- comps ----------

PEER_COLUMNS = {"ticker": "Ticker", "price": "Price, $", "forward_eps": "Forward EPS, $",
                "adjust_revenue": "Adjust revenue, $M", "adjust_ebitda": "Adjust EBITDA, $M",
                "adjust_net_income": "Adjust net income, $M", "reason": "Why it belongs, and sources"}


def times(value):
    return "n/m" if value is None else f"{value:.1f}x"


def percent(value):
    return "n/m" if value is None else f"{value:.1%}"


def dollars(value):
    return "n/m" if value is None else f"${value:,.2f}"


def comps_inputs(history, market):
    """The typed-in part. Returns the company's own inputs, the peers, and the date of the prices."""
    ticker = history.ticker
    if st.session_state.get("comps_company") != ticker:
        st.session_state.comps_company, st.session_state.comps_version = ticker, 0
        st.session_state.comps_start = store.load_comps(ticker) or (comps.PeerInput(ticker), [], date.today())
    own, listed, price_date = st.session_state.comps_start
    version = st.session_state.comps_version
    key = lambda name: f"{ticker}-comps-{name}" + (f"-{version}" if version else "")

    st.subheader("Peers")
    if st.button("Find peers again" if listed else "Find peers", type="secondary" if listed else "primary",
                 key=f"{ticker}-find-peers",
                 help="Searches SEC filings for similar companies, then reads and prices the best matches. "
                      "Rows you added yourself stay."):
        start_over = store.load_comps(ticker) or (own, listed, price_date)
        st.session_state.comps_start = pick_peers(history, start_over[0], start_over[1])
        st.session_state.comps_version = version + 1
        st.rerun()
    if st.session_state.get("comps_note"):
        st.info(st.session_state.pop("comps_note"))
    st.caption("The app picks these and says why. You can change, add or remove any of them. Forward EPS is an analyst "
               "estimate the app can't look up, so it's optional: type it and note where it came from. "
               "Use the adjustments to take out one-offs or businesses that were sold.")
    splits = {p.ticker: p.split for p in listed}
    start = pd.DataFrame([[getattr(p, f) for f in PEER_COLUMNS] for p in listed], columns=list(PEER_COLUMNS))
    numbers = [f for f in PEER_COLUMNS if f not in ("ticker", "reason")]
    start = start.astype({f: float for f in numbers} | {"ticker": str, "reason": str})
    edited = st.data_editor(
        start, key=key("peers"), num_rows="dynamic", hide_index=True,
        column_config={f: (st.column_config.NumberColumn(n, format="%.2f" if "$M" not in n else "%.0f")
                           if f in numbers else st.column_config.TextColumn(n, width="large" if f == "reason" else None))
                       for f, n in PEER_COLUMNS.items()})
    rows = []
    for row in edited.to_dict("records"):
        name = str(row["ticker"] or "").strip().upper()
        if not name or name in ("NAN", "NONE", ticker) or name in [r.ticker for r in rows]:
            continue
        blank = lambda f: None if pd.isna(row[f]) else float(row[f])
        rows.append(comps.PeerInput(name, blank("price"), blank("forward_eps"),
                                    *(blank(f) or 0.0 for f in numbers[2:]),
                                    "" if pd.isna(row["reason"]) else str(row["reason"]), splits.get(name, 1.0)))

    st.markdown(f"**{ticker}'s own numbers**")
    c = st.columns(5)
    number = lambda v: None if v is None else float(v)
    box = lambda i, label, field, **more: c[i].number_input(label, value=number(getattr(own, field)), key=key(field), **more)
    eps = box(0, "Forward EPS, $", "forward_eps")
    adjustments = [box(i, PEER_COLUMNS[f], f, step=1.0) for i, f in enumerate(numbers[2:], start=1)]
    day = c[4].date_input("Date of the peer prices", value=price_date, key=key("date"))
    note = st.text_area("Where these came from", value=own.reason, key=key("reason"), height=80)
    mine = comps.PeerInput(ticker, None, eps, *adjustments, note)
    if (mine, rows, day) != store.load_comps(ticker) and (rows or mine != comps.PeerInput(ticker)):
        store.save_comps(ticker, mine, rows, day)
    return replace(mine, price=market.share_price, split=market.split), rows, day


def read_one(ticker, book):
    """Read a peer's filings and price. None if either is missing or it's a different kind of business."""
    try:
        company = peers.load(ticker)
    except ModelError:
        return None
    quote = prices.market(ticker, company.filed)
    return quote if quote["price"] and company.book == book else None


def pick_peers(history, own, listed):
    """Find, read and price the best matches. Returns what the peer table should start from."""
    ticker, year = history.ticker, history.years[-1]
    mine = [p for p in listed if not p.reason.startswith("Picked by the app")]
    picked, skipped = [], []
    with st.status(f"Looking for companies like {ticker}") as status:
        revenue = history.lines["revenue"].get(year)
        # Some mortgage funds file no revenue total. Size only ranks the candidates, so a rough stand-in will do.
        ranked = find_peers.find(ticker, revenue.amount if revenue and revenue.amount > 0 else
                                 max(1.0, history.lines["total_assets"][year].amount * .05))
        waiting = [(c.ticker, why) for c, why in ranked if c.ticker not in {ticker, *[p.ticker for p in mine]}]
        with ThreadPoolExecutor(READ_AT_ONCE) as pool:
            own_filings = pool.submit(read_one, ticker, history.book)
            while waiting and len(picked) + len(mine) < PEERS_WANTED and len(skipped) <= 8:
                size = min(READ_AT_ONCE, PEERS_WANTED - len(picked) - len(mine))
                group, waiting = waiting[:size], waiting[size:]
                status.update(label=f"Reading {', '.join(name for name, _ in group)} "
                                    f"({len(picked) + len(mine)} of {PEERS_WANTED} peers so far)")
                for (name, why), quote in zip(group, pool.map(lambda pair: read_one(pair[0], history.book), group)):
                    if quote:
                        picked.append(comps.PeerInput(name, quote["price"], reason=why, split=quote["split"]))
                    else:
                        skipped.append(name)
            own_filings.result()  # so the table opens without another click; errors show on the comps screen
    note = f"Found {len(picked)} peers." if picked else "No similar companies could be read. Add peers by hand below."
    if skipped:
        note += f" Skipped {', '.join(skipped)}: no usable filings or price, or a different kind of business."
    st.session_state.comps_note = note
    start = (own, mine + picked, date.today())
    store.save_comps(ticker, *start)
    return start


def read_peers(ticker, names):
    """Load what's saved. Go to the SEC only on a click."""
    found, missing = {}, []
    for name in names:
        saved = peers.load_saved(name)
        if saved:
            found[name] = saved
        else:
            missing.append(name)
    left, right = st.columns(2)
    if missing and left.button(f"Read filings for {', '.join(missing)}", key=f"{ticker}-read-peers", type="primary"):
        wanted = missing
    elif found and right.button("Check for newer filings", key=f"{ticker}-refresh-peers"):
        wanted = names
    else:
        wanted = []
    for name in wanted:
        try:
            with st.spinner(f"Reading {name}'s latest 10-K and 10-Qs"):
                found[name] = peers.load(name, refresh=True)
        except ModelError as error:
            st.error(str(error))
    return found


def comps_screen(history, market, projection, result):
    ticker = history.ticker
    mine, rows, day = comps_inputs(history, market)
    if not rows:
        st.info("Press Find peers to see how the market values similar companies.")
        return None, day
    found = read_peers(ticker, [ticker, *[r.ticker for r in rows]])
    rows = [r for r in rows if r.ticker in found]
    if ticker not in found or not rows:
        return None, day
    c = comps.compare((found[ticker], mine), [(found[r.ticker], r) for r in rows])
    unpriced = [r.ticker for r in rows if not r.price]
    if unpriced:
        st.warning("No price yet for " + ", ".join(unpriced) + ", so their multiples are blank.")

    if not market.share_price:
        st.info(f"Add {ticker}'s share price on the Assumptions screen to see its own multiples.")

    st.subheader("Multiples")
    st.caption("Last twelve months. n/m means the figure is zero, negative or missing, and it's left out of the median.")
    multiples, quality = comps.columns(history.book)
    show = lambda k: percent if k == "fcf_yield" else times
    size, size_name = ("market_cap", "Market value, $B") if history.book else ("enterprise_value", "Enterprise value, $B")
    line = lambda company, m: [escape(f"{company.name} ({company.ticker})"),
                               "n/m" if m[size] is None else money(m[size] / 1000),
                               *[show(k)(m[k]) for k, _ in multiples], *[percent(m[k]) for k, _ in quality]]
    company, _, own = c.subject
    body = [("total", line(company, own)), *[("", line(p, m)) for p, _, m in c.peers]]
    for i, name in enumerate(("25th percentile", "Median", "75th percentile")):
        body.append(("total" if i == 1 else "", [name, "", *[show(k)(c.quartiles[k][i] if c.quartiles[k] else None)
                                                             for k, _ in multiples], *[""] * len(quality)]))
    table(["", size_name, *[n for _, n in multiples], *[n for _, n in quality]], body)

    st.subheader(f"What {ticker} would be worth at its peers' multiples")
    st.caption("Low and high are the peers' 25th and 75th percentiles.")
    body = [("", [n, *[dollars(v) for v in c.implied.get(k, (None,) * 3)]]) for k, n in multiples]
    body.append(("total", ["Book value model" if history.book else "DCF", "", dollars(result.per_share) if result else "n/m", ""]))
    body.append(("", ["Share price", "", dollars(market.share_price), ""]))
    table(["", "Low", "Median", "High"], body)

    if result and c.quartiles.get("ev_ebitda"):
        st.subheader("Is the DCF's terminal value reasonable?")
        assumed, today = comps.exit_multiple(projection, result), c.quartiles["ev_ebitda"][1]
        st.markdown(f"The DCF assumes {ticker} is worth **{assumed:.1f}x EBITDA** at the end of year 5. "
                    f"Its peers trade at a median of **{today:.1f}x** today.")

    for p, _, _ in [c.subject, *c.peers]:
        if p.problems:
            st.warning(f"{p.ticker}: these sections of its filings don't add up: {', '.join(p.problems)}.")
    with st.expander("Where the twelve-month figures come from"):
        st.caption("$ millions. Click a number to open its filing.")
        linked = lambda v: (f'<td><a href="{escape(v.url, quote=True)}" target="_blank" '
                            f'title="{escape(v.label, quote=True)}">{money(v.amount)}</a></td>')
        for p, _, _ in [c.subject, *c.peers]:
            st.markdown(f"**{p.name}, twelve months to {p.as_of}**")
            table(["", "10-K year", "+ this year so far", "- same period last year", "Twelve months"],
                  [("", [escape(export._name(f)), *[linked(v) for v in p.flows[f]], money(p.ltm(f))])
                   for f in (("revenue", "net_income") if history.book else peers.FLOWS)])
    return c, day


# ---------- valuation ----------

def book_model_screen(history, projection):
    st.caption("$ millions. Book value grows by whatever profit isn't paid out.")
    first = projection.opening_year
    body = []
    for line, name in (("net_income", "Net income"), ("paid_out", "Paid out to shareholders"), ("equity", "Book value at year end")):
        actual = {"net_income": book_value.income(history, first),
                  "equity": projection.lines["equity"][first]}.get(line)
        body.append(("total" if line == "equity" else "", [name, "" if actual is None else money(actual),
                                                           *[money(projection.lines[line][y]) for y in projection.years]]))
    table(["", f"FY{first} actual", *[f"FY{y}" for y in projection.years]], body)


def book_valuation_screen(history, projection, a, market, today, result, compared, price_date):
    st.markdown("The value is today's book value plus the profit the company earns above its cost of equity. "
                "If it earns exactly its cost of equity, it's worth exactly its book value.")
    st.subheader("The check: the same value from dividends alone")
    st.caption(f"Discounting what shareholders are paid gives ${result.dividend_per_share:,.2f} a share, against "
               f"${result.per_share:,.2f} from book value. The two methods use the same inputs, so they have to match.")
    st.subheader("Sensitivity: value per share")
    st.caption("Cost of equity down the side, terminal growth across the top.")
    sensitivity(result.grid, "Cost of equity")
    st.subheader("Excel")
    file = BytesIO()
    failed = abs(result.per_share - result.dividend_per_share) >= .001
    if not failed:
        export.export_book(history, a, market, today, file, compared, price_date)
    download(history, file, today, failed)


def sensitivity(grid, side):
    table([side, *[f"{g:.2%}" for g in grid.growths]],
          [("", [f"{w:.2%}", *[f'<td class="{"mid" if i == j == 2 else ""}">{"n/a" if v is None else f"${v:,.2f}"}</td>'
                               for j, v in enumerate(row)]])
           for i, (w, row) in enumerate(zip(grid.waccs, grid.per_share))])


def download(history, file, today, blocked):
    st.download_button("Download the model", file.getvalue(), disabled=blocked,
                       file_name=f"{history.ticker.lower()}-model-{today}.xlsx", type="primary",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    st.caption("Fix the failed checks first." if blocked else
               "Open it in Excel and save it once before you send it. Until then, previews can show blank cells.")


def valuation_screen(history, projection, a, market, today, result, failures, compared, price_date):
    st.subheader("Free cash flow, $ millions")
    table(["", *[f"FY{y}" for y in projection.years]],
          [("total", ["Free cash flow", *[money(result.free_cash_flow[y]) for y in projection.years]])])
    st.caption("Stock compensation is not added back, because it is a real cost to shareholders. "
               "Operating leases are not counted as debt.")

    st.subheader("Sensitivity: value per share")
    st.caption("Discount rate (WACC) down the side, terminal growth across the top.")
    sensitivity(result.grid, "WACC")

    st.subheader("Excel")
    file = BytesIO()
    if not failures:
        export.export(history, a, market, today, file, compared, price_date)
    download(history, file, today, bool(failures))


# ---------- page ----------

def main():
    st.title("Filing Model")
    left, right, _ = st.columns([2, 2, 4], vertical_alignment="bottom")
    ticker = left.text_input("Ticker", key="ticker", placeholder="AAPL").strip().upper().replace(".", "-")
    refresh = right.button("Get the latest 10-Ks", disabled=not ticker)
    if not ticker:
        st.info("Type the ticker of any company that files 10-Ks with the SEC and press Enter. "
                "Companies you've opened before load without the internet.")
        return
    history = open_company(ticker, refresh)
    year = history.years[-1]

    st.header(f"{history.name} ({history.ticker})")
    headline = st.container()
    if history.note:
        st.info(history.note)
    tabs = st.tabs(["Company", "Assumptions", "Model", "Comps", "Valuation"])
    saved = store.load(ticker, year, history.book)
    with tabs[0]:
        manual = fill_gaps(history, saved[3] if saved else [])
        company_screen(history)
    if data.needed_gaps(history):
        for tab in tabs[1:]:
            tab.info("Fill in the missing numbers on the Company screen first.")
        return

    # Boxes keep their own state, so the starting values only change on a new company or a reset.
    if st.session_state.get("company") != (ticker, year):
        st.session_state.company, st.session_state.version = (ticker, year), 0
        st.session_state.work = saved[:3] if saved else first_look(history)
    with tabs[1]:
        screen = book_assumptions_screen if history.book else assumptions_screen
        a, market, today = screen(history, *st.session_state.work, st.session_state.version)
    if saved != (a, market, today, manual):
        store.save(ticker, year, a, market, today, manual)

    model, worth = (book_value.project, book_value.value) if history.book else (engine.project, valuation.value)
    projection = model(history, a)
    failures = [] if history.book else failed_checks(projection)
    with tabs[2]:
        if history.book:
            book_model_screen(history, projection)
        else:
            model_screen(history, projection, failures)
    try:
        result = worth(projection, history, a, market, today)
    except ModelError as error:
        headline.error(str(error))
        result = None
    with tabs[3]:
        compared, price_date = comps_screen(history, market, projection, result)
    if result is None:
        return
    with tabs[4]:
        if history.book:
            book_valuation_screen(history, projection, a, market, today, result, compared, price_date)
        else:
            valuation_screen(history, projection, a, market, today, result, failures, compared, price_date)
    if not history.book and data.check_subtotals(history):
        headline.warning("Some figures in the filings don't add up to the reported totals, so treat this value "
                         "with care. The gaps are at the bottom of the Company screen.")
    c = headline.columns(5)
    c[0].metric("Value per share", f"${result.per_share:,.2f}")
    c[1].metric("Against the price", "No price yet" if result.upside is None else f"{result.upside:+.1%}")
    c[2].metric(*(("Cost of equity", f"{result.cost_of_equity:.2%}") if history.book else ("WACC", f"{result.wacc:.2%}")))
    c[3].metric("Value from after year 5", f"{result.terminal_share:.0%}" if 0 <= result.terminal_share <= 1.5 else "n/m")
    if history.book and result.per_share < .01:
        headline.warning("The company has lost money on average over the last three years, so the default return on equity "
                         "is zero and so is the value. Set the returns you expect on the Assumptions screen.")
    elif result.per_share <= 0:
        headline.warning("These inputs give a negative value. The usual causes: last year was a loss or a bad year that "
                         "the defaults repeat, heavy spending on new plants, or a lending arm whose debt is counted "
                         "as the company's own. Look at the yearly assumptions before you read anything into it.")
    c[4].metric("Model checks", "Fail" if failures else "Pass")


try:
    main()
except ModelError as error:
    st.error(str(error))
