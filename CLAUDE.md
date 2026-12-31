# Stock analyst

Given a company name and ticker, use the `analyze-stock` skill. It fetches data, runs seven analyst agents and writes a report with a long-term buy, hold or sell verdict. To find ideas across NYSE and Nasdaq, use `scan-market`.

- `scripts/fetch_stock.py` does all fetching and calculation. Add new metrics there, not as mental arithmetic in a prompt.
- `.claude/agents/` has one file per analyst. `.claude/skills/analyze-stock/SKILL.md` runs them and defines the report.
- `data/` is overwritten on each run. `reports/` is kept.
- P/E by year, margins, forward vs current revenue growth, and debt to equity lead every report.
- The user invests long term in US stocks (NYSE and Nasdaq).
- All Yahoo access goes through `scripts/yahoo.py`, which limits speed and stops on a rate limit. Never bypass it, remove its limits, use proxies, or loop over tickers another way.
- Agents should read few web pages: at most 6 each, never retrying a site that refuses.
- Look three years ahead or more. Next year is usually priced in, so strong long-term evidence is what earns high confidence. `scripts/outlook.py` does the scenario arithmetic.
- `portfolio.csv` is private: never commit it, send it anywhere, or copy holdings into reports. Never ask for a brokerage login.
- `verdicts.csv` records every verdict; `scripts/track.py review` compares them with the S&P 500.
- No blank-check SPACs. Former SPACs are fine if the business has proven itself; always disclose it.
- Missing data is reported as missing, never estimated.
