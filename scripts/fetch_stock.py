#!/usr/bin/env python3
"""Fetch market data for a stock and compute the metrics the agents analyze.

Usage: fetch_stock.py TICKER [--peers T1,T2,...]
Writes data/<TICKER>.json. All ratios are fractions (0.25 = 25%) unless the key ends in _pct.
A null value means the data was unavailable; it is never estimated.
"""
import argparse
import json
import math
import re
import sys
from datetime import date, datetime, timedelta, timezone

from yahoo import DATA_DIR, is_fresh, yf

CACHE_MINUTES = 30


def num(x):
    """Return a finite float, or None."""
    try:
        x = float(x)
    except (TypeError, ValueError):
        return None
    return x if math.isfinite(x) else None


def div(a, b, positive_only=False):
    """a / b, or None if missing. positive_only: None when b <= 0 (ratio not meaningful)."""
    a, b = num(a), num(b)
    if a is None or not b or (positive_only and b < 0):
        return None
    return a / b


def change(new, old):
    ratio = div(new, old, True)
    return None if ratio is None else ratio - 1


def positive(x):
    """Multiples of negative earnings are not meaningful."""
    x = num(x)
    return x if x is not None and x > 0 else None


def clean(o):
    if isinstance(o, dict):
        return {k: clean(v) for k, v in o.items()}
    if isinstance(o, list):
        return [clean(v) for v in o]
    if isinstance(o, float):
        if not math.isfinite(o):
            return None
        return round(o, 4) if abs(o) < 1000 else round(o, 2)
    return o


def quote_time(info):
    ts = num(info.get("regularMarketTime"))
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="seconds") if ts else None


def cell(df, col, *names):
    """First available line item from a statement column."""
    for n in names:
        if n in df.index and col in df.columns:
            v = num(df.loc[n, col])
            if v is not None:
                return v
    return None


def cagr(new, old, years):
    if new is None or old is None or old <= 0 or new <= 0 or years <= 0:
        return None
    return (new / old) ** (1 / years) - 1


def annual_columns(inc):
    """Statement columns that hold real data, oldest first."""
    return [c for c in sorted(inc.columns) if cell(inc, c, "Total Revenue") is not None]


def annual_history(t):
    inc, bal, cf = t.income_stmt, t.balance_sheet, t.cashflow
    rows = []
    for c in inc.columns:
        rev = cell(inc, c, "Total Revenue")
        if rev is None:
            continue
        op = cell(inc, c, "Operating Income")
        ebit = cell(inc, c, "EBIT")
        ni = cell(inc, c, "Net Income Common Stockholders", "Net Income")
        interest = cell(inc, c, "Interest Expense")
        tax = cell(inc, c, "Tax Rate For Calcs")
        equity = cell(bal, c, "Stockholders Equity")
        ic = cell(bal, c, "Invested Capital")
        fcf = cell(cf, c, "Free Cash Flow")
        ocf = cell(cf, c, "Operating Cash Flow")
        sbc = cell(cf, c, "Stock Based Compensation")
        nopat = op * (1 - tax) if op is not None and tax is not None else None
        rows.append({
            "fiscal_year_end": str(c.date()),
            "revenue": rev,
            "operating_income": op,
            "net_income": ni,
            "diluted_eps": cell(inc, c, "Diluted EPS"),
            "diluted_shares": cell(inc, c, "Diluted Average Shares"),
            "operating_cash_flow": ocf,
            "capex": cell(cf, c, "Capital Expenditure"),
            "free_cash_flow": fcf,
            "stock_based_comp": sbc,
            "buybacks": cell(cf, c, "Repurchase Of Capital Stock"),
            "dividends_paid": cell(cf, c, "Cash Dividends Paid"),
            "total_debt": cell(bal, c, "Total Debt"),
            "cash_and_st_investments": cell(
                bal, c, "Cash Cash Equivalents And Short Term Investments", "Cash And Cash Equivalents"),
            "stockholders_equity": equity,
            "gross_margin": div(cell(inc, c, "Gross Profit"), rev),
            "operating_margin": div(op, rev),
            "net_margin": div(ni, rev),
            "fcf_margin": div(fcf, rev),
            "roe_year_end": div(ni, equity, True),
            "roic_year_end": div(nopat, ic, True),
            "debt_to_equity": div(cell(bal, c, "Total Debt"), equity, True),
            "current_ratio": div(cell(bal, c, "Current Assets"), cell(bal, c, "Current Liabilities")),
            "interest_coverage": div(ebit, interest, True),
            "cash_conversion_ocf_to_ni": div(ocf, ni, True),
            "sbc_to_revenue": div(sbc, rev),
        })
    rows.sort(key=lambda r: r["fiscal_year_end"])
    for prev, cur in zip(rows, rows[1:]):
        cur["revenue_growth"] = change(cur["revenue"], prev["revenue"])
    growth = {}
    if len(rows) > 1:
        a, b = rows[0], rows[-1]
        n = int(b["fiscal_year_end"][:4]) - int(a["fiscal_year_end"][:4])
        growth = {"years": n}
        for k in ("revenue", "operating_income", "net_income", "diluted_eps", "free_cash_flow", "diluted_shares"):
            growth[f"{k}_cagr"] = cagr(b[k], a[k], n)
    return rows, growth


def quarterly_history(t):
    q = t.quarterly_income_stmt
    rows = []
    for c in q.columns:
        rev = cell(q, c, "Total Revenue")
        if rev is None:
            continue
        rows.append({
            "quarter_end": str(c.date()),
            "revenue": rev,
            "gross_margin": div(cell(q, c, "Gross Profit"), rev),
            "operating_margin": div(cell(q, c, "Operating Income"), rev),
            "net_income": cell(q, c, "Net Income Common Stockholders", "Net Income"),
            "diluted_eps": cell(q, c, "Diluted EPS"),
        })
    return sorted(rows, key=lambda r: r["quarter_end"])


def snapshot(info):
    """Headline metrics, comparable across the stock and its peers."""
    same_ccy = info.get("currency") == info.get("financialCurrency")
    cap, fcf = info.get("marketCap"), info.get("freeCashflow")
    # Multiples mixing price and statements are wrong when currencies differ (e.g. ADRs).
    x = lambda v: positive(v) if same_ccy else None
    return {
        "name": info.get("longName") or info.get("shortName"),
        "currency": info.get("currency"),
        "financial_currency": info.get("financialCurrency"),
        "market_cap": num(cap),
        "pe_trailing": positive(info.get("trailingPE")),
        "pe_forward": positive(info.get("forwardPE")),
        "peg": positive(info.get("pegRatio") or info.get("trailingPegRatio")),
        "ev_to_ebitda": x(info.get("enterpriseToEbitda")),
        "ev_to_revenue": x(info.get("enterpriseToRevenue")),
        "price_to_sales": x(info.get("priceToSalesTrailing12Months")),
        "price_to_book": x(info.get("priceToBook")),
        "fcf_yield_ttm_levered": div(fcf, cap) if same_ccy else None,
        "dividend_yield_pct": num(info.get("dividendYield")),
        "revenue_growth_latest_q_yoy": num(info.get("revenueGrowth")),
        "earnings_growth_latest_q_yoy": num(info.get("earningsGrowth")),
        "gross_margin_ttm": num(info.get("grossMargins")),
        "operating_margin_latest_q": num(info.get("operatingMargins")),
        "net_margin_ttm": num(info.get("profitMargins")),
        "roe_ttm": num(info.get("returnOnEquity")),
        "debt_to_equity_latest_q": div(info.get("debtToEquity"), 100),
    }


def fiscal_years(info, annual, rev):
    """Which fiscal years Yahoo's rows mean. After a yearly report its annual table can lag for weeks, and its
    "current year" (0y) and "next year" (+1y) rows move on at different times."""
    day = lambda key: datetime.fromtimestamp(num(info[key]), timezone.utc).date() if num(info.get(key)) else None
    table_end = date.fromisoformat(annual[-1]["fiscal_year_end"]) if annual else None
    ended = day("lastFiscalYearEnd")
    behind = bool(table_end and ended and (ended - table_end).days > 180)
    last = ended if behind else table_end
    plus = lambda n: str(last + timedelta(days=round(365.25 * n))) if last else None
    # Yahoo's 12-month revenue is the whole new year once its last quarter is the year's last quarter.
    reported = num(info.get("totalRevenue")) if behind and day("mostRecentQuarter") == ended else None
    near = lambda a, b: bool(a and b) and abs(a / b - 1) < 0.02
    get = lambda period, col: num(rev.loc[period, col]) if period in rev.index and col in rev.columns else None
    # True when "+1y" still means the year that is running now, not the one after it.
    late = behind and near(get("+1y", "yearAgoRevenue"), reported) and near(get("0y", "avg"), reported)
    return {"table_end": str(table_end) if table_end else None, "table_behind": behind, "rows_late": late,
            "reported_revenue": reported, "last_reported_fy_end": str(last) if last else None,
            "current_fy_end": plus(1), "next_fy_end": plus(2)}


def year_pair(table, years, avg="avg", year_ago=None):
    """Estimates for the running and the next fiscal year."""
    get = lambda period, col: num(table.loc[period, col]) if period in table.index and col in table.columns else None
    if years["rows_late"]:
        return get("+1y", avg), None
    # The year before "+1y" is the running year, also when "0y" still shows the year that has ended.
    return (get("+1y", year_ago) if years["table_behind"] else None) or get("0y", avg), get("+1y", avg)


def pe_path(price, currency, eps_table, years, trend=None):
    """P/E on this and next fiscal year's EPS estimates. Yahoo has no third year, so that is a labelled range."""
    usable = eps_table[eps_table["currency"] == currency]  # never mix currencies
    e1, e2 = year_pair(usable, years, year_ago="yearAgoEps")
    g = change(e2, e1)
    pe2 = positive(div(price, e2))
    # Yahoo's two estimate tables sometimes disagree about the same year.
    conflicts = {}
    rows = (("0y", e1, "current_fy"), ("+1y", e2, "next_fy"))
    for period, value, label in rows[1:] if years["table_behind"] else rows:  # "0y" may be the ended year then
        other = num(trend.loc[period].get("current")) if trend is not None and period in trend.index else None
        if value and other and abs(other / value - 1) > 0.05:
            conflicts[label] = {"used": value, "other_yahoo_table": other, "pe_on_other": positive(div(price, other))}
    basis = eps_table.loc["+1y"].get("methodology") if "+1y" in eps_table.index else None
    third = None
    if pe2 and g is not None:
        ends = sorted([pe2, pe2 / (1 + g)])
        third = {"low": ends[0], "high": ends[1],
                 "basis": "NOT a forecast: range between flat EPS and next year's EPS growth repeating once more"}
    return {"current_fy": positive(div(price, e1)), "next_fy": pe2, "third_fy_illustration": third,
            "eps_current_fy": e1, "eps_next_fy": e2, "eps_growth_next_fy": g,
            "eps_basis": basis, "estimate_conflicts": conflicts}


def key_metrics(t, info, annual, quarterly, warnings, years):
    """The metrics that lead every report."""
    snap = snapshot(info)
    rev, eps = t.revenue_estimate, t.earnings_estimate
    est = lambda df, period, col: num(df.loc[period, col]) if period in df.index and col in df.columns else None
    last = annual[-1] if annual else {}
    behind = years["table_behind"]
    actual = years["reported_revenue"] if behind else last.get("revenue")
    if behind:
        warnings.append(f"Yahoo's annual table stops at {years['table_end']}, but the year to "
                        f"{years['last_reported_fy_end']} is already reported. Yearly margins, debt, cash flow and the "
                        "reverse DCF are from the older year; take the newer ones from the company's release.")
    if years["rows_late"]:
        warnings.append("Yahoo has no estimates yet for the year after the running one, so next_fy is empty.")
    path = pe_path(num(info.get("regularMarketPrice")), info.get("currency"), eps, years, t.eps_trend)
    for label, c in path["estimate_conflicts"].items():
        warnings.append(f"Yahoo gives two EPS estimates for {label}: {c['used']:.2f} and {c['other_yahoo_table']:.2f}. "
                        "Confirm on the web which is right before relying on that year's P/E.")
    if path["eps_basis"] == "normalized":
        warnings.append("Forward EPS is normalized (it leaves out some costs, often stock pay) while trailing EPS is "
                        "as reported. Part of the drop from trailing to forward P/E is this difference, not growth.")
    this_fy, next_fy = year_pair(rev, years, year_ago="yearAgoRevenue")
    # Yahoo's own growth column relies on a year-ago figure that is sometimes wrong,
    # so growth is computed from reported revenue instead.
    year_ago = est(rev, "0y", "yearAgoRevenue")
    if not behind and actual and year_ago and abs(year_ago / actual - 1) > 0.05:
        warnings.append(f"Yahoo's prior-year revenue ({year_ago:,.0f}) disagrees with the last reported year "
                        f"({actual:,.0f}). Forward growth uses the reported figure; check estimates on the web.")
    g_now = change(actual, last.get("revenue")) if behind else last.get("revenue_growth")
    g_this, g_next = change(this_fy, actual), change(next_fy, this_fy)
    diff = g_next - g_now if g_next is not None and g_now is not None else None
    trend = None if diff is None else "accelerating" if diff > 0.01 else "slowing" if diff < -0.01 else "steady"
    pe_t, pe_f = snap["pe_trailing"], snap["pe_forward"]
    return {
        "forward_pe": pe_f,
        "trailing_pe": pe_t,
        "forward_pe_vs_trailing": change(pe_f, pe_t),
        "forward_pe_note": None if pe_f else "Not meaningful: expected loss, or no estimate",
        "pe_by_year": path,
        "fiscal_years": {k: years[k] for k in ("last_reported_fy_end", "current_fy_end", "next_fy_end")},
        "margins": {
            "last_fy_end": last.get("fiscal_year_end"),
            "gross_last_fy": last.get("gross_margin"),
            "operating_last_fy": last.get("operating_margin"),
            "net_last_fy": last.get("net_margin"),
            "operating_latest_q": snap["operating_margin_latest_q"],
            "net_ttm": snap["net_margin_ttm"],
            "operating_first_fy_shown": annual[0]["operating_margin"] if annual else None,
            "net_first_fy_shown": annual[0]["net_margin"] if annual else None,
            "first_fy_end": annual[0]["fiscal_year_end"] if annual else None,
        },
        "revenue_growth": {
            "last_reported_fy": g_now,
            "last_reported_fy_end": years["last_reported_fy_end"],
            "current_fy_estimate": g_this,
            "next_fy_estimate": g_next,
            "next_fy_vs_last_reported": trend,
            "latest_quarter_yoy_actual": snap["revenue_growth_latest_q_yoy"],
            "latest_quarter_end": quarterly[-1]["quarter_end"] if quarterly else None,
        },
        "revenue": {"last_reported_fy": actual, "current_fy_estimate": this_fy, "next_fy_estimate": next_fy,
                    "next_fy_low": next_fy and est(rev, "+1y", "low"), "next_fy_high": next_fy and est(rev, "+1y", "high"),
                    "analysts": est(rev, "+1y", "numberOfAnalysts"), "currency": info.get("financialCurrency")},
        "debt_to_equity": snap["debt_to_equity_latest_q"],
        "debt_to_equity_last_fy": last.get("debt_to_equity"),
        "debt_to_equity_note": None if snap["debt_to_equity_latest_q"] is not None
        else "Unavailable; may mean negative equity, check the annual balance sheet",
    }


def pv_equity(fcf, g, r, terminal):
    """10-year FCF growing at g, then terminal growth, discounted at r."""
    pv, cash = 0.0, fcf
    for y in range(1, 11):
        cash *= 1 + g
        pv += cash / (1 + r) ** y
    return pv + cash * (1 + terminal) / (r - terminal) / (1 + r) ** 10


def reverse_dcf(ev, fcf, terminal=0.025):
    """Annual FCF growth over 10 years needed to justify today's enterprise value."""
    if not ev or not fcf or fcf <= 0 or ev <= 0:
        return None
    out = {"base_fcf": fcf, "enterprise_value": ev, "terminal_growth": terminal, "implied_10y_fcf_growth": {}}
    for r in (0.08, 0.09, 0.10):
        lo, hi = -0.5, 1.0
        if not pv_equity(fcf, lo, r, terminal) <= ev <= pv_equity(fcf, hi, r, terminal):
            out["implied_10y_fcf_growth"][f"at_{r:.0%}_discount"] = None
            continue
        for _ in range(60):
            mid = (lo + hi) / 2
            lo, hi = (mid, hi) if pv_equity(fcf, mid, r, terminal) < ev else (lo, mid)
        out["implied_10y_fcf_growth"][f"at_{r:.0%}_discount"] = lo
    return out


def technicals(t, benchmark):
    h = t.history(period="2y")
    if len(h) < 30:
        return None
    c = h["Close"].dropna()
    price = float(c.iloc[-1])
    sma = lambda n: float(c.tail(n).mean()) if len(c) >= n else None
    delta = c.diff().dropna()
    up = delta.clip(lower=0).ewm(alpha=1 / 14, adjust=False).mean().iloc[-1]
    down = (-delta.clip(upper=0)).ewm(alpha=1 / 14, adjust=False).mean().iloc[-1]
    macd = c.ewm(span=12, adjust=False).mean() - c.ewm(span=26, adjust=False).mean()
    signal = macd.ewm(span=9, adjust=False).mean()
    ret = lambda s, n: float(s.iloc[-1] / s.iloc[-1 - n] - 1) if len(s) > n else None
    b = benchmark.history(period="2y")["Close"].dropna()
    periods = {"1m": 21, "3m": 63, "6m": 126, "12m": 252}
    year = c.tail(252)
    vol = h["Volume"]
    return {
        "as_of": str(c.index[-1].date()),
        "price": price,
        "sma_20": sma(20), "sma_50": sma(50), "sma_200": sma(200),
        "price_vs_sma_50": div(price, sma(50)) - 1 if sma(50) else None,
        "price_vs_sma_200": div(price, sma(200)) - 1 if sma(200) else None,
        "rsi_14": 100.0 if down == 0 else float(100 - 100 / (1 + up / down)),
        "macd": float(macd.iloc[-1]), "macd_signal": float(signal.iloc[-1]),
        "high_52w_close": float(year.max()), "low_52w_close": float(year.min()),
        "low_20d": float(h["Low"].tail(20).min()), "high_20d": float(h["High"].tail(20).max()),
        "low_60d": float(h["Low"].tail(60).min()), "high_60d": float(h["High"].tail(60).max()),
        "returns": {k: ret(c, n) for k, n in periods.items()},
        "benchmark": benchmark.ticker,
        "benchmark_returns": {k: ret(b, n) for k, n in periods.items()},
        "volatility_annualized_1y": float(year.pct_change().std() * math.sqrt(252)),
        "max_drawdown_2y": float((c / c.cummax() - 1).min()),
        "volume_20d_vs_3m": div(vol.tail(20).mean(), vol.tail(63).mean()),
        "note": "Prices are adjusted for splits and dividends.",
    }


def benchmark_for(ticker):
    if ticker.endswith((".NS", ".BO")):
        return "^NSEI"
    if ticker.endswith(".L"):
        return "^FTSE"
    return "^GSPC"


def peer(ticker):
    try:
        info = yf.Ticker(ticker).info
        if not info.get("marketCap"):
            return ticker, {"error": "no data found"}
        return ticker, snapshot(info)
    except Exception as e:  # one bad peer should not sink the run
        return ticker, {"error": str(e)}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ticker")
    ap.add_argument("--peers", default="", help="comma-separated peer tickers")
    ap.add_argument("--refresh", action="store_true", help=f"ignore data fetched in the last {CACHE_MINUTES} minutes")
    args = ap.parse_args()
    ticker = args.ticker.strip().upper()
    if not re.fullmatch(r"[A-Z0-9&][A-Z0-9.&-]*", ticker):
        sys.exit(f"Invalid ticker: {ticker!r}")
    peers = [p.strip().upper() for p in args.peers.split(",") if p.strip()]

    path = DATA_DIR / f"{ticker}.json"
    if not args.refresh and is_fresh(path, CACHE_MINUTES):
        cached = json.loads(path.read_text())
        if set(peers) <= set(cached["peers"]):
            print(f"{cached['company']} ({ticker}) {cached['price']} -> {path} (cached, {cached['fetched_at']})")
            print(json.dumps(cached["key_metrics"], indent=2))
            for w in cached["warnings"]:
                print("WARNING:", w)
            return

    t = yf.Ticker(ticker)
    try:
        info = t.info
    except Exception as e:
        sys.exit(f"Could not fetch {ticker}: {e}")
    if not info.get("regularMarketPrice"):
        sys.exit(f"No data for {ticker}. Check the symbol; non-US stocks need a suffix, "
                 "e.g. RELIANCE.NS (NSE), RELIANCE.BO (BSE), SHEL.L (London).")
    if info.get("quoteType") != "EQUITY":
        sys.exit(f"{ticker} is a {info.get('quoteType')}, not a company stock.")

    warnings = []

    def safe(label, fn, default=None):
        try:
            return fn()
        except Exception as e:
            warnings.append(f"{label} unavailable: {e}")
            return default

    peer_data = dict(peer(p) for p in peers)
    annual, growth = safe("annual statements", lambda: annual_history(t), ([], {}))
    tech = safe("technicals", lambda: technicals(t, yf.Ticker(benchmark_for(ticker))))
    if info.get("sector") == "Financial Services":
        warnings.append("Financial company: FCF, reverse DCF, EV multiples, ROIC, current ratio and debt/equity can "
                        "be misleading. For banks and insurers rely on ROE, price/book and sector metrics (NIM, "
                        "CET1, NPLs, combined ratio) from filings.")
    same_ccy = info.get("currency") == info.get("financialCurrency")
    if not same_ccy:
        warnings.append(f"Shares trade in {info.get('currency')} but statements are in "
                        f"{info.get('financialCurrency')}: price-to-statement multiples are left null.")
    quarterly = safe("quarterly statements", lambda: quarterly_history(t), [])
    years = safe("fiscal years", lambda: fiscal_years(info, annual, t.revenue_estimate), {})
    key = safe("key metrics", lambda: key_metrics(t, info, annual, quarterly, warnings, years), {})
    import checks  # here, not at the top: checks.py uses helpers from this file
    bank = info.get("sector") == "Financial Services"  # these three do not fit banks and insurers
    deeper = {
        "estimate_changes": safe("estimate changes", lambda: checks.estimate_changes(t, years)),
        "pe_vs_own_history": safe("P/E history", lambda: checks.pe_history(t, positive(info.get("trailingPE"))))
        if same_ccy else None,
        "return_on_new_investment": safe("return on new investment", lambda: checks.new_investment(t)) if not bank else None,
        "accounting": safe("accounting checks", lambda: checks.accounting_flags(t)) if not bank else None,
        "debt_due": safe("debt due", lambda: checks.debt_due(t)) if not bank else None,
    }
    last_fcf = annual[-1]["free_cash_flow"] if annual else None

    out = {
        "ticker": ticker,
        "company": info.get("longName") or info.get("shortName"),
        "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": "Yahoo Finance via yfinance (unofficial, quotes may be delayed)",
        "warnings": warnings,
        "profile": {k: info.get(k) for k in
                    ("sector", "industry", "country", "fullTimeEmployees", "fullExchangeName", "longBusinessSummary")},
        "price": num(info.get("regularMarketPrice")),
        "price_time": quote_time(info),
        "key_metrics": key,
        "snapshot": snapshot(info),
        "deeper_checks": deeper,
        "annual": annual,
        "growth_over_period": growth,
        "quarterly": quarterly,
        "reverse_dcf": reverse_dcf(num(info.get("enterpriseValue")), last_fcf) if same_ccy else None,
        "management": [{k: o.get(k) for k in ("name", "title", "age", "totalPay")}
                       for o in info.get("companyOfficers", [])[:8]],
        "listed_since": datetime.fromtimestamp(info["firstTradeDateMilliseconds"] / 1000, timezone.utc).date().isoformat()
        if info.get("firstTradeDateMilliseconds") else None,
        "analysts": {k: info.get(k) for k in
                     ("recommendationKey", "recommendationMean", "numberOfAnalystOpinions", "targetLowPrice",
                      "targetMeanPrice", "targetMedianPrice", "targetHighPrice", "trailingEps", "forwardEps")},
        "ownership_and_risk": {k: info.get(k) for k in
                               ("beta", "heldPercentInsiders", "heldPercentInstitutions", "shortPercentOfFloat",
                                "shortRatio", "payoutRatio")},
        "technicals": tech,
        "peers": peer_data,
    }
    path.write_text(json.dumps(clean(out), indent=2, default=str, allow_nan=False))
    print(f"{out['company']} ({ticker}) {out['price']} {info.get('currency')} -> {path}")
    print(json.dumps(clean(key), indent=2))
    for w in warnings:
        print("WARNING:", w)
    for p, d in peer_data.items():
        if "error" in d:
            print(f"WARNING: peer {p}: {d['error']}")


if __name__ == "__main__":
    main()
