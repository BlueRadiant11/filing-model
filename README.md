# Filing Model

Type a ticker. The app reads the company's 10-Ks from the SEC and builds a three-statement forecast, a valuation and a peer comparison. You change the assumptions, and it exports the whole thing to Excel with live formulas.

## Run it

```
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
echo 'EDGAR_IDENTITY="Your Name you@example.com"' > .env   # the SEC asks for a contact
.venv/bin/streamlit run app.py
```

Tests: `.venv/bin/python -m pytest`

## What it does

- **Reads the filing itself.** Every number links to its 10-K. Each section is checked against the total the company printed, and any difference is shown, not hidden.
- **Picks the model that fits.** A DCF for most companies. Banks, insurers and firms that hold clients' money are valued on book value and the return they earn on it.
- **Finds the peers.** It looks at industry, size and which companies name each other in their 10-Ks, and says why it picked each one.
- **Checks itself.** The balance sheet has to balance and cash has to tie in every forecast year, or the export is blocked.

## What it doesn't do well

- The starting assumptions are defaults, not opinions. A value built only on defaults means nothing until you replace them.
- **Lending arms.** Ford's and GM's customer loans are funded with debt that counts against the DCF, so the default value is negative.
- **REITs and utilities.** They keep spending more than they earn and fund it with debt and new shares, so the DCF is often far too low. Use the peer comparison.
- **Write-offs and unusual years.** Last year's margins are repeated, so a bad year looks permanent until you change it.
- **No 10-K, no model.** Foreign companies that file 20-Fs, and new holding companies or spin-offs, get a message instead.
- Peers are limited to companies that file 10-Ks, and forward earnings have to be typed in.
- Share prices come from Yahoo Finance's public chart feed, which can stop working without notice. You can type the price instead.

## How it was built

Built with Claude Code. I set what it should do, made the calls along the way and tried it as it was built. Claude wrote the code and the tests.
