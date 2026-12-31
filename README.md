# Stock analyst

## Setup

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

## Use

Run `claude` in this folder, then:

```
/analyze-stock Apple AAPL           full report from seven analysts
/analyze-stock Apple AAPL quick     key metrics only
/scan-market                        strong companies at a reasonable price, from every sector
/scan-market cheap                  lowest forward P/E stocks, quality checked
/scan-market quality 10             only companies above $10 billion
/check-portfolio                    too much in one stock or sector?
/check-portfolio verdicts           how past verdicts did against the S&P 500
```

To use the portfolio check, copy `portfolio.example.csv` to `portfolio.csv` and fill it in, or paste your holdings to `/check-portfolio update`. The file stays on your computer and is never committed. No brokerage login is needed.

Each full report gives a quality rating and a long-term **buy, hold or sell** verdict. Reports are saved in `reports/`.

| Agent | Covers |
|---|---|
| company-analyst | What it does, order backlog, plans, management, history, SPAC check |
| growth-analyst | Forward vs current revenue growth, EPS growth, guidance |
| long-term-analyst | Three-year outlook, what is priced in, strength of long-term evidence |
| valuation-analyst | Forward P/E, PEG, EV/EBITDA, peers, reverse DCF |
| financial-health-analyst | Debt to equity, margins, ROE/ROIC, cash flow |
| technical-analyst | Trend, RSI, MACD, returns vs the index |
| news-risk-analyst | Recent news, catalysts, risks, bear case |

To change what an analyst looks at, edit its file in `.claude/agents/`.

## Staying within site limits

- No login is used, so no account of yours can be banned. The most likely penalty is Yahoo temporarily blocking your internet address.
- Requests are limited to one per second, and recent data is reused (30 minutes for a stock, 60 for a scan).
- If Yahoo says "too many requests", everything stops for an hour.
- `yfinance` is unofficial and not endorsed by Yahoo, so this lowers the risk but cannot remove it. For guaranteed access, use a data provider with an official API key.

Data comes from Yahoo Finance through the unofficial `yfinance` library, so quotes can be delayed and figures are occasionally wrong. Check important numbers against company filings. This is research, not financial advice.
