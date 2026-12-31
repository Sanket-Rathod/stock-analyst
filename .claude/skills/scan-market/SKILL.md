---
name: scan-market
description: Scan NYSE and Nasdaq for long-term stock candidates, either strong companies at a reasonable price (quality) or the lowest forward P/E (cheap). Use when the user asks for cheap stocks, lowest forward P/E, best bets, or stock ideas across the market.
argument-hint: "[quality|cheap] [minimum market cap in $ billions]"
---

# Scan the market

Request: $ARGUMENTS

Pick the mode:

- **quality**: strong companies first, then the best-priced ones in each sector. Use it for "best bets", "good companies", long-term ideas, or when no mode is given.
- **cheap**: lowest forward P/E first. Use it only when the user asks for the lowest P/E or cheapest stocks.

1. Run from the project root (about 3 to 5 minutes, deliberately slow so Yahoo does not block us; use a 10 minute timeout):

   ```bash
   .venv/bin/python scripts/scan_market.py --mode quality
   ```

   Add `--min-cap N` if the user gave a minimum size in $ billions. If it reports a rate limit, tell the user when to retry and stop.

2. Read `data/quality-scan.json` (quality) or `data/market-scan.json` (cheap). Pick up to 5 **best candidates** from stocks where `passes_all_checks` is true. Do not just take the lowest P/E: weigh forward P/E, expected revenue growth, debt to equity and ROE together. Prefer different sectors. In quality mode, also use `history`: steady margins matter, and a P/E on average profit far above the forward P/E means the price relies on profits staying high. Treat `possible_peak_earnings` with suspicion: cyclical companies look cheapest just before profits fall. A very high ROE with high debt to equity usually means thin equity, not quality. If fewer than 5 deserve it, give fewer.

3. For each pick, do one web search for why it is cheap: peak-cycle profits, a lawsuit, a one-off gain, a pending takeover. Also look for a growth driver that lasts beyond next year, such as backlog, contracts or multi-year targets, since next year is usually priced in; prefer picks that have one, and say when you found none. Check too whether it listed through a SPAC. Never pick a blank-check shell. A former SPAC is allowed only with real profits, a track record since listing and no heavy dilution, and you must say it was one. Drop picks where the low P/E is explained by a serious problem, and say so.

4. Reply with:
   - When prices were taken, how many stocks were scanned, and the size floor
   - **Best candidates**: ticker, what the company does in 2 plain sentences, price, forward P/E for this and next fiscal year (`pe_by_year`; the third year is only an illustration, label it so), operating and net margin, revenue growth now and next year, debt to equity, ROE, why it is cheap, main risk
   - In cheap mode, **Lowest forward P/E overall**: the 10 lowest in `checked`, with the check each one failed
   - What was left out (`excluded`), in one line

Call these candidates to research, not buys. A buy, hold or sell verdict, with backlog, plans, management and history, needs the full analysis: offer to run `/analyze-stock` on the ones the user likes. Do not start it for all of them.
