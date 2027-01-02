"""Deeper checks used by fetch_stock.py: estimate changes, P/E history, returns on new investment,
accounting warning signs and debt due. Every function returns None or null fields when data is missing."""
from fetch_stock import annual_columns, cell, change, div, num, positive


def shift(now, before):
    """Relative change that also works for losses: a smaller loss is positive."""
    now, before = num(now), num(before)
    return None if now is None or not before else (now - before) / abs(before)


def estimate_changes(t, years):
    """How analysts' EPS forecasts moved over the last 90 days."""
    trend, rev = t.eps_trend, t.eps_revisions
    out = {}
    labels = (("0y", "current_fy"), ("+1y", "next_fy"))
    if years["rows_late"]:
        labels = (("+1y", "current_fy"),)
    elif years["table_behind"]:  # "0y" may still be the year that has ended
        labels = (("+1y", "next_fy"),)
    for period, label in labels:
        if period not in trend.index:
            continue
        row = trend.loc[period]
        c30, c90 = shift(row.get("current"), row.get("30daysAgo")), shift(row.get("current"), row.get("90daysAgo"))
        r = rev.loc[period] if period in rev.index else {}
        out[label] = {
            "eps_now": num(row.get("current")), "eps_90_days_ago": num(row.get("90daysAgo")),
            "change_30d": c30, "change_90d": c90,
            "analysts_raising_30d": num(r.get("upLast30days")), "analysts_cutting_30d": num(r.get("downLast30days")),
            "direction": None if c90 is None else "rising" if c90 > 0.01 else "falling" if c90 < -0.01 else "flat",
        }
    return out or None


def pe_history(t, trailing_pe):
    """Month-end trailing P/E for up to five years, on reported annual EPS known at the time."""
    inc = t.income_stmt
    eps = [(c, cell(inc, c, "Diluted EPS")) for c in sorted(inc.columns)]
    eps = [(c, e) for c, e in eps if e is not None]
    prices = t.history(period="5y", auto_adjust=False)["Close"].dropna()
    prices.index = prices.index.tz_localize(None)
    monthly = prices.groupby(prices.index.to_period("M")).last()
    values = []
    for month, price in monthly.items():
        # Annual results are public roughly 60 days after the year ends.
        known = [e for c, e in eps if (month.end_time - c).days >= 60]
        if known and known[-1] > 0:
            values.append(float(price) / known[-1])
    if len(values) < 24:
        return {"months": len(values), "note": "Not enough profitable history to compare"}
    s = sorted(values)
    median = s[len(s) // 2]
    return {
        "months": len(s), "median": median, "low_quarter": s[len(s) // 4], "high_quarter": s[3 * len(s) // 4],
        "trailing_pe_now": trailing_pe, "now_vs_median": change(trailing_pe, median),
        "share_of_months_cheaper_than_now": sum(v < trailing_pe for v in s) / len(s) if trailing_pe else None,
        "note": "Reported (GAAP) EPS. Compare with the trailing P/E, never with a forward P/E.",
    }


def new_investment(t):
    """Extra after-tax operating profit earned per extra dollar invested."""
    inc, bal = t.income_stmt, t.balance_sheet
    rows = []
    for c in annual_columns(inc):
        op, tax, ic = cell(inc, c, "Operating Income"), cell(inc, c, "Tax Rate For Calcs"), cell(bal, c, "Invested Capital")
        if None not in (op, tax, ic):
            rows.append((c, op * (1 - tax), ic))
    if len(rows) < 3:
        return None
    (c0, p0, i0), (c1, p1, i1) = rows[0], rows[-1]
    grew = i1 - i0 > 0.05 * abs(i0)
    return {
        "from": str(c0.date()), "to": str(c1.date()),
        "extra_profit": p1 - p0, "extra_capital": i1 - i0,
        "return_on_new_capital": (p1 - p0) / (i1 - i0) if grew else None,
        "note": None if grew else "Invested capital barely grew or shrank (often from buybacks), so the ratio is not "
                                  "meaningful. If profit still grew, the business needs little new capital.",
    }


def accounting_flags(t):
    """Warning signs, each worth a look in the filings. A flag is a question, not proof of a problem."""
    inc, bal, cf = t.income_stmt, t.balance_sheet, t.cashflow
    cols = annual_columns(inc)
    if len(cols) < 2:
        return None
    old, new = cols[-2], cols[-1]
    sales = change(cell(inc, new, "Total Revenue"), cell(inc, old, "Total Revenue"))
    receivables = change(cell(bal, new, "Accounts Receivable", "Receivables"), cell(bal, old, "Accounts Receivable", "Receivables"))
    inventory = change(cell(bal, new, "Inventory"), cell(bal, old, "Inventory"))
    ni, ocf, assets = cell(inc, new, "Net Income"), cell(cf, new, "Operating Cash Flow"), cell(bal, new, "Total Assets")
    accruals = div(ni - ocf, assets) if None not in (ni, ocf) else None
    unusual = [div(cell(inc, c, "Total Unusual Items"), abs(cell(inc, c, "Pretax Income") or 0)) for c in cols]
    repeated = sum(1 for u in unusual if u is not None and u < -0.05)
    gap = lambda g: None if g is None or sales is None else g - sales > 0.10
    return {
        "fiscal_year": str(new.date()), "sales_growth": sales,
        "receivables_growth": receivables, "inventory_growth": inventory,
        "accruals_to_assets": accruals, "unusual_items_to_pretax_income_by_year": unusual,
        "goodwill_and_intangibles_to_assets": div(cell(bal, new, "Goodwill And Other Intangible Assets"), assets),
        "flags": {
            "receivables_outgrew_sales_by_10_points": gap(receivables),
            "inventory_outgrew_sales_by_10_points": gap(inventory),
            "profit_well_above_cash": None if accruals is None else accruals > 0.05,
            "one_time_costs_in_2_or_more_years": repeated >= 2 if any(u is not None for u in unusual) else None,
        },
    }


def debt_due(t):
    """What is owed within a year against the cash to pay it. Later due dates are only in the annual report."""
    inc, bal, cf = t.income_stmt, t.balance_sheet, t.cashflow
    cols = [c for c in annual_columns(inc) if c in bal.columns]
    if not cols:
        return None
    c = cols[-1]
    soon = cell(bal, c, "Current Debt", "Current Debt And Capital Lease Obligation")
    cash = cell(bal, c, "Cash Cash Equivalents And Short Term Investments", "Cash And Cash Equivalents")
    fcf = cell(cf, c, "Free Cash Flow")
    total = cell(bal, c, "Total Debt")
    rates = {str(x.date()): div(cell(inc, x, "Interest Expense"), cell(bal, x, "Total Debt"), True) for x in cols}
    covered = None if None in (soon, cash) else cash + max(fcf or 0, 0) >= soon
    return {
        "as_of": str(c.date()), "due_within_1_year": soon, "long_term_debt": cell(bal, c, "Long Term Debt"),
        "total_debt_including_leases": total, "cash_and_st_investments": cash, "free_cash_flow": fcf,
        "years_of_fcf_to_repay_all_debt": positive(div(total, fcf, True)),
        "approx_interest_rate_by_year": rates, "cash_and_fcf_cover_debt_due": covered,
    }
