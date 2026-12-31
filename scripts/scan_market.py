#!/usr/bin/env python3
"""Scan NYSE and Nasdaq for long-term candidates.

--mode cheap (default): lowest forward P/E first, then quality checks. Writes data/market-scan.json.
--mode quality: strong businesses first, then the best-priced ones in every sector, with checks on
  several years of profits. Writes data/quality-scan.json.

Usage: scan_market.py [--mode cheap|quality] [--min-cap BILLIONS] [--deep N] [--refresh]

Cheap mode, stage 1: list every NYSE/Nasdaq stock above the size and volume floor (250 per request).
Cheap mode, stage 2: take the N lowest forward P/Es whose earnings are positive and not expected to fall,
         and run quality checks on each. A low P/E alone is often a warning, not a bargain.
Fractions: 0.25 = 25%.
"""
import argparse
import json
import sys
from datetime import datetime, timezone

from fetch_stock import cagr, cell, change, clean, div, num, pe_path, positive, quote_time
from yahoo import DATA_DIR, is_fresh, yf

CACHE_MINUTES = 60
CYCLICAL_SECTORS = {"Energy", "Basic Materials"}
CYCLICAL_WORDS = ("Semiconductor", "Marine Shipping", "Computer Hardware", "Auto", "Airlines", "Steel", "Residential")
EXCHANGES = ["NYQ", "NMS", "NGM", "NCM"]  # NYSE and the three Nasdaq tiers
MIN_AVG_VOLUME = 200_000
SECTORS = ["Technology", "Healthcare", "Industrials", "Consumer Cyclical", "Consumer Defensive",
           "Communication Services", "Financial Services", "Energy", "Basic Materials", "Utilities", "Real Estate"]
MAX_QUALITY_PE = 25


def quality_filters(sector):
    """Yahoo-side filters, in percent. Debt to equity must be >= 0: negative equity would pass a plain "< 100"."""
    Q, ltm = yf.EquityQuery, ".lasttwelvemonths"
    filters = [Q("eq", ["sector", sector]), Q("gt", ["returnonequity" + ltm, 15]),
               Q("gt", ["netincomemargin" + ltm, 5]), Q("gt", ["totalrevenues1yrgrowth" + ltm, 3])]
    if sector != "Financial Services":
        filters.append(Q("btwn", ["totaldebtequity" + ltm, 0, 100]))
    return filters


def list_market(min_cap, extra=()):
    Q = yf.EquityQuery
    query = Q("and", [Q("eq", ["region", "us"]), Q("is-in", ["exchange", *EXCHANGES]),
                      Q("gte", ["intradaymarketcap", min_cap]), Q("gt", ["avgdailyvol3m", MIN_AVG_VOLUME]), *extra])
    quotes, offset = {}, 0
    while True:
        page = yf.screen(query, size=250, offset=offset, sortField="intradaymarketcap", sortAsc=False)
        for q in page["quotes"]:
            if "-P" not in q["symbol"]:  # preferred shares show a meaningless P/E
                quotes[q["symbol"]] = q
        offset += 250
        if not page["quotes"] or offset >= page["total"]:
            return list(quotes.values()), page["total"]


def basic(q):
    return {
        "ticker": q["symbol"], "name": q.get("longName") or q.get("shortName"),
        "price": num(q.get("regularMarketPrice")), "price_time": quote_time(q),
        "market_cap": num(q.get("marketCap")),
        "forward_pe": positive(q.get("forwardPE")), "trailing_pe": positive(q.get("trailingPE")),
        "eps_forward_vs_trailing": change(q.get("epsForward"), q.get("epsTrailingTwelveMonths")),
        "change_52w_pct": num(q.get("fiftyTwoWeekChangePercent")),
    }


def deep_check(row):
    t = yf.Ticker(row["ticker"])
    info = t.info
    financial = info.get("sector") == "Financial Services"
    est = t.revenue_estimate
    this_fy = num(est.loc["0y", "avg"]) if "0y" in est.index else None
    next_fy = num(est.loc["+1y", "avg"]) if "+1y" in est.index else None
    path = pe_path(row["price"], info.get("currency"), t.earnings_estimate, t.eps_trend)
    trend = t.eps_trend
    eps_change = change(trend.loc["+1y"].get("current"), trend.loc["+1y"].get("90daysAgo")) if "+1y" in trend.index else None
    ok_pe = [p for p in (path["current_fy"], path["next_fy"]) if p]
    industry = info.get("industry") or ""
    row.update({
        "summary": info.get("longBusinessSummary"),
        "pe_by_year": path,
        "next_fy_eps_estimate_change_90d": eps_change,
        "possible_peak_earnings": info.get("sector") in CYCLICAL_SECTORS or any(w in industry for w in CYCLICAL_WORDS)
        or (row["eps_forward_vs_trailing"] or 0) > 0.75,
        "operating_margin_latest_q": num(info.get("operatingMargins")),
        "sector": info.get("sector"), "industry": info.get("industry"),
        "revenue_growth_latest_q_yoy": num(info.get("revenueGrowth")),
        "revenue_growth_next_fy_estimate": change(next_fy, this_fy),
        "debt_to_equity": div(info.get("debtToEquity"), 100),
        "roe_ttm": num(info.get("returnOnEquity")),
        "net_margin_ttm": num(info.get("profitMargins")),
        "free_cash_flow_ttm_levered": num(info.get("freeCashflow")),
        "analysts": num(info.get("numberOfAnalystOpinions")),
    })
    fcf = row["free_cash_flow_ttm_levered"]
    if fcf is None and not financial:  # Yahoo's summary sometimes omits it; use the last annual statement
        cf = t.cashflow
        fcf = cell(cf, max(cf.columns), "Free Cash Flow") if len(cf.columns) else None
        row["free_cash_flow_last_fy"] = fcf
    test = lambda v, ok: None if v is None else ok(v)
    checks = {
        "eps_estimates_not_falling": test(eps_change, lambda v: v > -0.05),
        # Yahoo's headline forward P/E must agree with the dated, same-currency EPS estimates.
        "forward_pe_verified": test(ok_pe or None, lambda v: 0.75 * min(v) <= row["forward_pe"] <= 1.25 * max(v)),
        "not_a_shell_company": industry != "Shell Companies",
        "operating_margin_positive": test(row["operating_margin_latest_q"], lambda v: v > 0),
        "revenue_expected_to_grow": test(row["revenue_growth_next_fy_estimate"], lambda v: v > 0.02),
        "revenue_growing_now": test(row["revenue_growth_latest_q_yoy"], lambda v: v > 0),
        "roe_above_12pct": test(row["roe_ttm"], lambda v: v > 0.12),
        "covered_by_5_analysts": test(row["analysts"], lambda v: v >= 5),
    }
    if not financial:  # these ratios do not work for banks and insurers
        checks["debt_to_equity_below_1"] = test(row["debt_to_equity"], lambda v: v < 1)
        checks["positive_free_cash_flow"] = test(fcf, lambda v: v > 0)
    row["checks"] = checks  # null = no data, which does not count as a pass
    row["passes_all_checks"] = all(v is True for v in checks.values())
    row["failed_or_unknown"] = [k for k, v in checks.items() if v is not True]
    return row


def history_check(row):
    """Is this a consistently good business, or one good year?"""
    inc = yf.Ticker(row["ticker"]).income_stmt
    years = []
    for c in sorted(inc.columns):
        rev, ni = cell(inc, c, "Total Revenue"), cell(inc, c, "Net Income Common Stockholders", "Net Income")
        if rev and ni is not None:
            years.append((c, rev, ni))
    if len(years) < 3:
        row["history"] = None
        extra = {"three_years_of_history": False}
    else:
        margins = [ni / rev for _, rev, ni in years]
        avg_margin = sum(margins) / len(margins)
        avg_income = sum(ni for *_, ni in years) / len(years)
        span = (years[-1][0] - years[0][0]).days / 365.25
        now = row["net_margin_ttm"]
        row["history"] = {
            "fiscal_years": len(years), "net_margin_by_year": margins, "average_net_margin": avg_margin,
            "revenue_cagr": cagr(years[-1][1], years[0][1], span),
            "pe_on_average_net_income": positive(div(row["market_cap"], avg_income)),
        }
        extra = {
            "three_years_of_history": True,
            "profitable_every_year": all(ni > 0 for *_, ni in years),
            "revenue_grew_over_period": (row["history"]["revenue_cagr"] or 0) > 0.03,
            # Margins far above the company's own average suggest a cyclical peak or a one-off gain.
            "margin_not_far_above_average": None if now is None or avg_margin <= 0 else now <= 1.5 * avg_margin,
        }
    row["checks"].update(extra)
    row["passes_all_checks"] = all(v is True for v in row["checks"].values())
    row["failed_or_unknown"] = [k for k, v in row["checks"].items() if v is not True]
    return row


def show(rows):
    pct = lambda v: "n/a" if v is None else f"{v:.0%}"
    n = lambda v: "n/a" if v is None else f"{v:.2f}"
    for r in rows:
        print(f"{r['ticker']:6} {(r['name'] or '')[:28]:28} ${r['price']:<9.2f} fwdPE {n(r['forward_pe']):>6} "
              f"rev next FY {pct(r.get('revenue_growth_next_fy_estimate')):>5} D/E {n(r.get('debt_to_equity')):>5} "
              f"ROE {pct(r.get('roe_ttm')):>5} op/net margin {pct(r.get('operating_margin_latest_q'))}/{pct(r.get('net_margin_ttm'))} "
              + (f"PE on avg profit {n(r['history']['pe_on_average_net_income'])} " if r.get("history") else "") +
              f"{'PEAK-EARNINGS RISK ' if r.get('possible_peak_earnings') else ''}{r.get('sector') or ''} | {', '.join(k + (' (no data)' if r['checks'][k] is None else '') for k in r['failed_or_unknown'])}")


def report(out, path):
    quality = out["mode"] == "quality"
    label = "QUALITY AT A REASONABLE PRICE" if quality else "LOW FORWARD P/E"
    print(f"{'Quality filters matched' if quality else 'Scanned'} {out['stocks_scanned']} NYSE/Nasdaq stocks above ${out['min_market_cap'] / 1e9:g}B at "
          f"{out['scanned_at']} -> {path}")
    good = [r for r in out["checked"] if r["passes_all_checks"]]
    print(f"\n{label}, PASSED ALL CHECKS ({len(good)} of {len(out['checked'])} checked)")
    show(good)
    print(f"\n{label}, FAILED OR MISSING A CHECK (reason at the end)")
    show([r for r in out["checked"] if not r["passes_all_checks"]])
    if out["errors"]:
        print("\nCould not check:", out["errors"])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mode", choices=["cheap", "quality"], default="cheap")
    ap.add_argument("--min-cap", type=float, default=2.0, help="minimum market cap in $ billions (default 2)")
    ap.add_argument("--deep", type=int, default=None, help="how many to quality-check (default 40 cheap, 55 quality; max 80)")
    ap.add_argument("--refresh", action="store_true", help=f"ignore a scan from the last {CACHE_MINUTES} minutes")
    args = ap.parse_args()
    if args.min_cap < 0.3:
        sys.exit("--min-cap must be at least 0.3: forward estimates for smaller companies are unreliable.")
    deep, min_cap = max(1, min(args.deep or (55 if args.mode == "quality" else 40), 80)), args.min_cap * 1e9

    quality = args.mode == "quality"
    path = DATA_DIR / ("quality-scan.json" if quality else "market-scan.json")
    if not args.refresh and is_fresh(path, CACHE_MINUTES):
        cached = json.loads(path.read_text())
        if cached["min_market_cap"] == min_cap and cached["deep"] == deep:
            print("(cached scan)")
            return report(cached, path)

    if quality:
        quotes, total = [], 0
        for sector in SECTORS:
            found, count = list_market(min_cap, quality_filters(sector))
            quotes += [{**q, "scan_sector": sector} for q in found]
            total += count
    else:
        quotes, total = list_market(min_cap)
    excluded = {"no_positive_forward_pe": 0, "currency_mismatch": 0, "loss_making_now": 0,
                "earnings_expected_to_fall_over_10pct": 0, "duplicate_share_class": 0}
    if quality:
        excluded[f"forward_pe_above_{MAX_QUALITY_PE}"] = 0
        excluded["earnings_spike_over_75pct"] = 0
    pool, names = [], set()
    for q in sorted(quotes, key=lambda q: num(q.get("forwardPE")) or 0):
        row = basic(q) | {"scan_sector": q.get("scan_sector")}
        if row["forward_pe"] is None:
            reason = "no_positive_forward_pe"
        elif q.get("currency") != q.get("financialCurrency"):
            reason = "currency_mismatch"  # foreign filers: EPS may be in another currency, giving a false P/E
        elif row["trailing_pe"] is None or row["eps_forward_vs_trailing"] is None:
            reason = "loss_making_now"
        elif row["eps_forward_vs_trailing"] < -0.10:
            reason = "earnings_expected_to_fall_over_10pct"
        elif quality and row["forward_pe"] > MAX_QUALITY_PE:
            reason = f"forward_pe_above_{MAX_QUALITY_PE}"
        elif quality and row["eps_forward_vs_trailing"] > 0.75:
            reason = "earnings_spike_over_75pct"  # recovery, cyclical peak or bad data, not steady quality
        elif row["name"] in names:
            reason = "duplicate_share_class"
        else:
            names.add(row["name"])
            pool.append(row)
            continue
        excluded[reason] += 1

    if quality:  # take turns between sectors, so that one cheap industry cannot fill the list
        rank, seen = {}, {}
        for r in pool:
            seen[r["scan_sector"]] = rank[r["ticker"]] = seen.get(r["scan_sector"], 0) + 1
        pool.sort(key=lambda r: (rank[r["ticker"]], r["forward_pe"]))

    checked, errors = [], {}
    for row in pool[:deep]:
        try:
            deep_check(row)
            checked.append(history_check(row) if quality else row)
        except Exception as e:
            errors[row["ticker"]] = str(e)
    checked.sort(key=lambda r: r["forward_pe"])
    out = clean({
        "mode": args.mode,
        "scanned_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": "Yahoo Finance via yfinance (unofficial; quotes can be about 15 minutes delayed)",
        "min_market_cap": min_cap, "min_avg_daily_volume": MIN_AVG_VOLUME, "deep": deep,
        "stocks_matching": total, "stocks_scanned": len(quotes),
        "excluded": excluded, "eligible": len(pool), "checked": checked, "errors": errors,
    })
    path.write_text(json.dumps(out, indent=2, allow_nan=False))
    report(out, path)


if __name__ == "__main__":
    main()
