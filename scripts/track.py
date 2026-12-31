#!/usr/bin/env python3
"""Record verdicts and see later whether they were right.

track.py log TICKER --verdict Buy|Hold|Sell --quality High|Average|Low --valuation Cheap|Fair|Expensive
                    --confidence High|Medium|Low
track.py review

Compares total return (dividends included) with SPY, an S&P 500 fund. Saved in verdicts.csv.
"""
import argparse
import csv
import json
import re
import sys
from datetime import date, timedelta
from pathlib import Path

from yahoo import DATA_DIR, is_fresh, yf

FILE = Path(__file__).resolve().parent.parent / "verdicts.csv"
FIELDS = ["date", "ticker", "price", "verdict", "quality", "valuation", "confidence"]


def rows():
    if not FILE.exists():
        return []
    with FILE.open(newline="") as f:
        return list(csv.DictReader(f))


def log(args):
    ticker = args.ticker.strip().upper()
    path = DATA_DIR / f"{ticker}.json"
    if not re.fullmatch(r"[A-Z0-9.&-]+", ticker) or not is_fresh(path, 24 * 60):
        sys.exit(f"No data for {ticker} from the last day. Run fetch_stock.py first.")
    entry = {"date": date.today().isoformat(), "ticker": ticker, "price": json.loads(path.read_text())["price"],
             "verdict": args.verdict, "quality": args.quality, "valuation": args.valuation,
             "confidence": args.confidence}
    kept = [r for r in rows() if (r["date"], r["ticker"]) != (entry["date"], ticker)]  # same day: replace
    with FILE.open("w", newline="") as f:
        w = csv.DictWriter(f, FIELDS)
        w.writeheader()
        w.writerows([*kept, entry])
    print(f"Logged {args.verdict} on {ticker} at {entry['price']}")


def review(_):
    all_rows = rows()
    if not all_rows:
        sys.exit("No verdicts logged yet.")
    today = date.today()
    start = min(date.fromisoformat(r["date"]) for r in all_rows) - timedelta(days=7)
    prices = {}

    def total_return(ticker, since):
        if ticker not in prices:
            prices[ticker] = yf.Ticker(ticker).history(start=start.isoformat())["Close"].dropna()  # dividends included
        s = prices[ticker]
        before = s[[d.date() <= since for d in s.index]]
        return float(s.iloc[-1] / before.iloc[-1] - 1) if len(before) else None

    results = []
    for r in all_rows:
        since = date.fromisoformat(r["date"])
        days = (today - since).days
        try:
            stock, market = total_return(r["ticker"], since), total_return("SPY", since)
        except Exception as e:
            print(f"{r['ticker']}: could not check ({e})")
            continue
        if stock is None or market is None:
            print(f"{r['ticker']}: no price history")
            continue
        edge = stock - market
        right = {"Buy": edge > 0, "Sell": edge < 0}.get(r["verdict"])
        early = days < 365
        results.append((r, right, early))
        outcome = "too early to judge" if early else "n/a" if right is None else "right" if right else "wrong"
        print(f"{r['date']} {r['ticker']:6} {r['verdict']:4} ({r['confidence']} confidence) {days:>4} days  "
              f"stock {stock:+.1%}  S&P 500 {market:+.1%}  difference {edge:+.1%}  {outcome}")
    judged = [(r, ok) for r, ok, early in results if not early and ok is not None]
    if judged:
        print(f"\nRight on {sum(ok for _, ok in judged)} of {len(judged)} Buy/Sell verdicts at least a year old.")
        for level in ("High", "Medium", "Low"):
            group = [ok for r, ok in judged if r["confidence"] == level]
            if group:
                print(f"  {level} confidence: {sum(group)} of {len(group)}")
    if len(judged) < 20:
        print("\nFewer than 20 verdicts are a year old, so this cannot yet separate skill from luck.")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(required=True)
    p = sub.add_parser("log")
    p.add_argument("ticker")
    p.add_argument("--verdict", choices=["Buy", "Hold", "Sell"], required=True)
    p.add_argument("--quality", choices=["High", "Average", "Low"], required=True)
    p.add_argument("--valuation", choices=["Cheap", "Fair", "Expensive"], required=True)
    p.add_argument("--confidence", choices=["High", "Medium", "Low"], required=True)
    p.set_defaults(run=log)
    sub.add_parser("review").set_defaults(run=review)
    args = ap.parse_args()
    args.run(args)


if __name__ == "__main__":
    main()
