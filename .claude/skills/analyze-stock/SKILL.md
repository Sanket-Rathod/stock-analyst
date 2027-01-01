---
name: analyze-stock
description: Analyze a stock from its company name and ticker, rate its quality and give a long-term buy, hold or sell verdict, covering forward P/E, forward vs current revenue growth, debt to equity, valuation, financial health, price trend, news and risks. Use when the user gives a company or ticker and wants analysis, asks whether to buy, hold or sell, or asks for a quick look at its key metrics.
argument-hint: <company name> <ticker> [quick]
---

# Analyze a stock

Request: $ARGUMENTS

## 1. Identify the stock

Work out the company and ticker. If only a name is given, find the ticker. The focus is NYSE and Nasdaq. If the name and ticker belong to different companies, stop and ask.

## 2. Fetch the data

Pick 3 to 5 listed peers with a similar business and size, then run from the project root:

```bash
.venv/bin/python scripts/fetch_stock.py TICKER --peers PEER1,PEER2,PEER3
```

If it fails, report the error and stop. Never carry on with numbers from memory, and never work around a rate limit pause. Check that the printed company name is the one requested. If a peer fails, continue without it.

## 3. Quick mode

If the user asked for `quick`, or only for the key metrics, do not start agents or write a report. Read the data file and reply with the key metrics table below plus one plain sentence on each metric. Give no verdict in quick mode: three metrics are not enough for one.

## 4. Run the analysts

Otherwise, start all seven agents in parallel, in a single message:

- `company-analyst`
- `growth-analyst`
- `long-term-analyst`
- `valuation-analyst`
- `financial-health-analyst`
- `technical-analyst`
- `news-risk-analyst`

Give each one the company, ticker, today's date and the absolute path to `data/TICKER.json`. Do not tell them what conclusion you expect. Wait for all seven.

## 5. Look three years ahead

Run the long-term analyst's low, base and high assumptions through the calculator. Never do this arithmetic yourself:

```bash
.venv/bin/python scripts/outlook.py TICKER --growth=LOW,BASE,HIGH --exit-pe=LOW,BASE,HIGH
```

If an assumption looks out of line with the evidence, change it and say so. If the script says the outlook does not work because the company has no profit, describe the path to profit instead.

Compare the growth needed for a 10% yearly return with the growth the evidence supports. That shows whether the good news is already priced in.

## 6. Decide the verdict

The user invests for the long term (5 years or more). Judge the business first, then the price.

**Quality**, from the business and management review, growth, financial health and the risk findings:

- **High**: steady growth, strong returns on capital, profits that turn into cash, manageable debt, no risk that threatens the business
- **Average**: solid, with one real weakness
- **Low**: shrinking, loss-making without a clear path, overloaded with debt, or facing a serious threat

**Verdict**, from quality and valuation:

| | Cheap | Fair | Expensive |
|---|---|---|---|
| **High** | Buy | Buy | Hold |
| **Average** | Buy | Hold | Hold or Sell |
| **Low** | Hold or Sell | Sell | Sell |

- **Hold** means keep it if owned, and wait for a better price or more proof if not. Say which.
- **Next year's growth alone never justifies a Buy.** It is usually priced in. A Buy needs a reason that lasts three years or more, and a base case return of about 10% a year or better.
- **Long-term evidence sets the confidence**: Strong evidence allows high confidence, Some allows medium at most, Weak allows low. It cannot make up for poor quality or missing data.
- **Falling estimates** (`estimate_changes` down more than 5% in 90 days for next year) or an unexplained accounting flag: no Buy with high confidence, and explain it next to the verdict.
- If the low case loses more than half the money, say so next to the verdict.
- You may depart from the table, but say so and why.
- Price trend never changes a long-term verdict. It may only inform timing.
- Give confidence as high, medium or low. If important data is missing or the analysts conflict, it is low. If there is too little evidence, say "No verdict" rather than guess.
- Always say what would change the verdict.

The verdict is about the company, so decide it before looking at the portfolio.

If `portfolio.csv` exists, run `.venv/bin/python scripts/portfolio.py --consider TICKER --amount DOLLARS`, with the amount the user named, or leave out `--amount`. Then say how well the stock fits: current weight, sector weight, and the most that could be added within the limits. Rough ceilings by confidence: high 8%, medium 4%, low 2% of the portfolio. These are rules of thumb, so say so. If there is no `portfolio.csv`, mention once that adding one enables this check. Never ask for a brokerage login.

## 7. Check and write the report

Check the numbers they quote against the data file and fix any mistakes. Where analysts disagree, explain the disagreement instead of averaging it away. If one failed, say so in the report.

Write `reports/TICKER-YYYY-MM-DD.md`:

1. **Title**: company, ticker, price with currency, date of the data
2. **Verdict**: Buy, Hold or Sell for the long term, quality (High, Average, Low), valuation (cheap, fair, expensive) and confidence, then 3 or 4 sentences on why and what would change it
3. **What the company does**: 3 or 4 plain sentences, no jargon
4. **Key metrics** (table below)
5. **Three-year outlook**: what is already priced in; the low, base and high table (EPS growth, exit P/E, price in 3 years, yearly return) with the reason for each assumption; the long-term evidence rating; and the five to ten year view. Label it as scenarios, not forecasts.
6. **Scorecard**: the seven scores with a one-line reason each. Do not combine them into one number.
7. **Order backlog, plans, management and company history**
8. **Warning signs**: estimate changes, P/E against its own history, return on new investment, accounting flags, debt due dates and customer concentration, one line each with the number
9. **Growth, Valuation, Financial health, Price trend, News and risks**: one section each, keeping the metric tables and source links
10. **Bull case and bear case**: 3 points each
11. **What to watch**: measurable things, with dates where known
12. **Data notes**: warnings, missing data, and the line "Research to support your own decision, not financial advice."

Keep portfolio details out of the report file, even though reports stay on this computer. Put them only in the reply.

Then record the verdict (skip this for "No verdict"; for "Hold or Sell", log the one you settled on):

```bash
.venv/bin/python scripts/track.py log TICKER --verdict Buy --quality High --valuation Cheap --confidence Medium
```

Reply with the verdict and its reasons, the key metrics table, the three-year outlook table, the scorecard, the portfolio fit and the report path.

## Key metrics table

Always use this format, filled from `key_metrics` and `peers`:

| Metric | Now | Forward | Reading |
|---|---|---|---|
| P/E | trailing P/E | forward P/E | against peer median forward P/E |
| P/E by fiscal year | this FY | next FY, third FY | falling because EPS rises, or not |
| Operating margin | last year, latest quarter | n/a | against the first year shown |
| Net margin | last year, last 12 months | n/a | against the first year shown |
| Revenue growth | last reported year | this year est., next year est. | accelerating, steady or slowing |
| Debt to equity | latest quarter | n/a | against last year and peer median |

For the third year, use a published consensus found by `long-term-analyst` or `valuation-analyst`, with its source. If there is none, show the `third_fy_illustration` range and label it "illustration, not a forecast".

Below it, give the latest quarter's year-over-year revenue growth, with its date.
