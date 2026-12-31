---
name: check-portfolio
description: Check the user's own holdings for too much in one stock or sector, set up or update their holdings file, or review how past verdicts turned out. Use when the user mentions their portfolio, holdings, Robinhood, position size, or asks whether past recommendations were right.
argument-hint: "[update | verdicts | TICKER DOLLARS]"
---

# Check the portfolio

Request: $ARGUMENTS

**Privacy**: holdings stay in `portfolio.csv`, which is never committed. Never put holdings in a report, web search or web page. Never ask for a Robinhood login, password or code, and do not use unofficial Robinhood tools.

- **Set up or update**: the user can paste their holdings or a screenshot of their positions. Write them to `portfolio.csv` as `ticker,shares,average_cost`, with an optional `CASH,<dollars>,` line. Show the result and ask them to confirm it. Ask about anything unreadable; never guess a number.
- **Check**: run `.venv/bin/python scripts/portfolio.py`. Explain the warnings in plain words, biggest first. Note that index funds also hold big companies the user may own directly.
- **Fit of a new stock**: add `--consider TICKER --amount DOLLARS`.
- **Past verdicts**: run `.venv/bin/python scripts/track.py review`. Do not draw conclusions from verdicts under a year old, or from fewer than 20.

The limits (10% per stock, 30% per sector) are common rules of thumb; change them with `--max-stock` and `--max-sector`. Selling can create a tax bill, so mention that before suggesting any trim.
