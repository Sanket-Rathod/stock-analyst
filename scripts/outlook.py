#!/usr/bin/env python3
"""Three-year return scenarios, and the growth today's price already assumes. Makes no web requests.

Usage: outlook.py TICKER --growth=LOW,BASE,HIGH --exit-pe=LOW,BASE,HIGH [--low-case-miss 0.10]

--growth         yearly EPS growth AFTER next fiscal year, as fractions (0.05,0.10,0.15)
--exit-pe        trailing P/E the stock might have three years from now
--low-case-miss  how far next year's EPS falls short of estimates in the low case (default 0.10)

Run fetch_stock.py first. The result is arithmetic on the assumptions given, not a forecast.
"""
import argparse
import json
import sys
from datetime import date

from yahoo import DATA_DIR

HORIZON = 3
TARGET = 0.10  # yearly return used for the "priced in" test


def three(text):
    values = [float(v) for v in text.split(",")]
    if len(values) != 3 or values != sorted(values):
        raise argparse.ArgumentTypeError("give three values from low to high, e.g. 0.05,0.10,0.15")
    return values


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ticker")
    ap.add_argument("--growth", type=three, required=True)
    ap.add_argument("--exit-pe", type=three, required=True)
    ap.add_argument("--low-case-miss", type=float, default=0.10)
    args = ap.parse_args()
    if args.growth[0] <= -1 or args.growth[2] > 1:
        sys.exit("Growth must be a fraction between -1 and 1: write 0.10 for 10%.")
    if args.exit_pe[0] <= 0 or not 0 <= args.low_case_miss < 1:
        sys.exit("Exit P/E must be positive, and the low-case miss between 0 and 1.")

    path = DATA_DIR / f"{args.ticker.strip().upper()}.json"
    if not path.exists():
        sys.exit(f"No data for {args.ticker}. Run fetch_stock.py first.")
    d = json.loads(path.read_text())
    eps = d["key_metrics"].get("pe_by_year", {}).get("eps_next_fy")
    fy_end = d["key_metrics"].get("fiscal_years", {}).get("next_fy_end")
    if "fiscal_years" not in d["key_metrics"]:
        sys.exit(f"The saved data for {args.ticker} is from an older version. Run fetch_stock.py again.")
    if not eps or eps <= 0 or not fy_end:
        sys.exit("No positive EPS estimate for next fiscal year, so a P/E-based outlook does not work here. "
                 "Judge the path to profit instead.")
    price = d["price"]
    dividend = (d["snapshot"].get("dividend_yield_pct") or 0) / 100
    # EPS estimates run to the end of next fiscal year; growth applies from there to three years from today.
    estimates_end = date.fromisoformat(fy_end).toordinal()
    years = HORIZON - (estimates_end - date.today().toordinal()) / 365.25

    def scenario(growth, exit_pe, miss=0.0):
        future_eps = eps * (1 - miss) * (1 + growth) ** years
        future_price = future_eps * exit_pe
        return {"eps_growth_after_next_fy": growth, "exit_pe": exit_pe, "eps_in_3y": round(future_eps, 2),
                "price_in_3y": round(future_price, 2),
                "yearly_return_with_dividends": round((future_price / price) ** (1 / HORIZON) - 1 + dividend, 3)}

    needed_eps = price * (1 + TARGET - dividend) ** HORIZON / args.exit_pe[1]
    out = {
        "ticker": d["ticker"], "price": price, "eps_next_fy_estimate": eps, "next_fy_end": fy_end,
        "years_of_growth_beyond_estimates": round(years, 2),
        "low": scenario(args.growth[0], args.exit_pe[0], args.low_case_miss) | {"eps_miss": args.low_case_miss},
        "base": scenario(args.growth[1], args.exit_pe[1]),
        "high": scenario(args.growth[2], args.exit_pe[2]),
        "priced_in": {
            "eps_growth_needed_for_10pct_a_year": round((needed_eps / eps) ** (1 / years) - 1, 3),
            "at_exit_pe": args.exit_pe[1],
            "reading": "Yearly EPS growth needed after next fiscal year. Below what the evidence supports: "
                       "the price leaves room. Above it: the good news is already priced in.",
        },
        "note": "Arithmetic on stated assumptions, not a forecast.",
    }
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
