#!/usr/bin/env python3
"""Check your portfolio for concentration, and how a new stock would fit.

Usage: portfolio.py [--consider TICKER --amount DOLLARS] [--max-stock 0.10] [--max-sector 0.30]

Reads portfolio.csv (ticker,shares,average_cost), with CASH as an optional ticker whose shares are dollars.
The file is private: it is never committed, and only ticker symbols are sent to Yahoo.
"""
import argparse
import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

from yahoo import DATA_DIR, is_fresh, yf

FILE = Path(__file__).resolve().parent.parent / "portfolio.csv"
QUOTES = DATA_DIR / "portfolio-quotes.json"
CACHE_MINUTES = 60


def load():
    if not FILE.exists():
        sys.exit("No portfolio.csv yet. Copy portfolio.example.csv to portfolio.csv and fill in your holdings.")
    holdings = {}
    with FILE.open(newline="") as f:
        for n, row in enumerate(csv.DictReader(f), start=2):
            try:
                ticker = row["ticker"].strip().upper().replace(".", "-")
                shares = float(row["shares"].replace(",", "").replace("$", ""))
                cost = float((row.get("average_cost") or "0").replace(",", "").replace("$", "") or 0)
            except (KeyError, ValueError, AttributeError):
                sys.exit(f"portfolio.csv line {n} is not valid. Expected: ticker,shares,average_cost")
            if not ticker or shares <= 0 or cost < 0:
                sys.exit(f"portfolio.csv line {n}: ticker missing, or shares/cost not positive.")
            old_shares, old_cost = holdings.get(ticker, (0, 0))
            total = old_shares + shares
            holdings[ticker] = (total, (old_shares * old_cost + shares * cost) / total)
    if not holdings:
        sys.exit("portfolio.csv has no holdings.")
    return holdings


def quotes(tickers):
    cached = json.loads(QUOTES.read_text()) if is_fresh(QUOTES, CACHE_MINUTES) else {}
    for t in tickers:
        if t in cached or t == "CASH":
            continue
        try:
            info = yf.Ticker(t).info
        except Exception:
            info = {}
        if not info.get("regularMarketPrice"):
            sys.exit(f"No price found for {t}. Check the symbol in portfolio.csv.")
        fund = info.get("quoteType") != "EQUITY"
        cached[t] = {"price": info["regularMarketPrice"], "fund": fund,
                     "sector": "Funds (not looked through)" if fund else info.get("sector") or "Unknown"}
    QUOTES.write_text(json.dumps(cached))
    return cached


def weights(values, q):
    total = sum(values.values())
    sectors = defaultdict(float)
    for t, v in values.items():
        sectors["Cash" if t == "CASH" else q[t]["sector"]] += v / total
    return total, {t: v / total for t, v in values.items()}, dict(sectors)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--consider", metavar="TICKER")
    ap.add_argument("--amount", type=float, default=0, help="dollars of new money to put in it")
    ap.add_argument("--max-stock", type=float, default=0.10)
    ap.add_argument("--max-sector", type=float, default=0.30)
    args = ap.parse_args()
    new = args.consider.strip().upper().replace(".", "-") if args.consider else None
    if args.amount < 0 or (args.amount and not new):
        sys.exit("--amount must be positive and needs --consider.")

    holdings = load()
    q = quotes([*holdings, *([new] if new else [])])
    price = lambda t: 1.0 if t == "CASH" else q[t]["price"]
    values = {t: s * price(t) for t, (s, _) in holdings.items()}
    total, stock_w, sector_w = weights(values, q)

    print(f"Portfolio value ${total:,.0f}\n\nHOLDINGS")
    for t, w in sorted(stock_w.items(), key=lambda x: -x[1]):
        cost = holdings[t][1]
        gain = f"{price(t) / cost - 1:+.0%}" if cost and t != "CASH" else "n/a"
        print(f"  {t:6} {w:6.1%}  ${values[t]:>12,.0f}  gain {gain:>6}  {'Cash' if t == 'CASH' else q[t]['sector']}")
    print("\nSECTORS")
    for s, w in sorted(sector_w.items(), key=lambda x: -x[1]):
        print(f"  {w:6.1%}  {s}")

    def warn(stock_w, sector_w):
        single = lambda t: t != "CASH" and not q[t]["fund"]
        found = [f"{t} is {w:.0%} (limit {args.max_stock:.0%})" for t, w in stock_w.items()
                 if single(t) and w > args.max_stock]
        found += [f"{s} is {w:.0%} (limit {args.max_sector:.0%})" for s, w in sector_w.items()
                  if s != "Cash" and not s.startswith("Funds") and w > args.max_sector]
        print("\nWARNINGS\n  " + ("\n  ".join(found) or "none"))

    warn(stock_w, sector_w)
    if new:
        print(f"\nIF YOU ADD ${args.amount:,.0f} OF {new} ({q[new]['sector']}), WITH NEW MONEY")
        _, after, after_s = weights({**values, new: values.get(new, 0) + args.amount}, q)
        print(f"  {new}: {stock_w.get(new, 0):.1%} -> {after[new]:.1%}")
        print(f"  {q[new]['sector']}: {sector_w.get(q[new]['sector'], 0):.1%} -> {after_s[q[new]['sector']]:.1%}")
        if not q[new]["fund"]:
            # Largest new-money purchase that keeps both the stock and its sector within the limits.
            room = lambda held, cap: max(0.0, (cap * total - held) / (1 - cap))
            in_sector = sector_w.get(q[new]["sector"], 0) * total
            limit = min(room(values.get(new, 0), args.max_stock), room(in_sector, args.max_sector))
            print(f"  Most you could add within both limits: ${limit:,.0f}")
        warn(after, after_s)
    if any(t != "CASH" and q[t]["fund"] for t in values):
        print("\nNote: funds are not looked through, so an index fund's own big tech holdings are not counted.")


if __name__ == "__main__":
    main()
