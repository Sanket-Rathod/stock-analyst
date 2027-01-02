"""Run: .venv/bin/python -m unittest discover tests"""
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from fetch_stock import fiscal_years, year_pair

ts = lambda day: datetime.fromisoformat(day).replace(tzinfo=timezone.utc).timestamp()
info = lambda end, revenue: {"lastFiscalYearEnd": ts(end), "mostRecentQuarter": ts(end), "totalRevenue": revenue}
rows = lambda now, before, nxt, nxt_before: pd.DataFrame(
    {"avg": [now, nxt], "yearAgoRevenue": [before, nxt_before]}, index=["0y", "+1y"])
pair = lambda rev, years: year_pair(rev, years, year_ago="yearAgoRevenue")
ANNUAL = [{"fiscal_year_end": "2025-11-30"}]


class FiscalYears(unittest.TestCase):
    def test_usual(self):
        rev = rows(26.6, 23.8, 28.0, 26.6)
        years = fiscal_years(info("2025-11-28", 25.9), ANNUAL, rev)
        self.assertEqual((years["table_behind"], years["next_fy_end"][:7]), (False, "2027-11"))
        self.assertEqual(pair(rev, years), (26.6, 28.0))

    def test_rows_moved_at_different_times(self):  # Adobe, December 2026
        rev = rows(26.61, 23.77, 29.47, 28.04)
        years = fiscal_years(info("2026-11-27", 26.64), ANNUAL, rev)
        self.assertEqual((years["table_behind"], years["rows_late"], years["next_fy_end"][:7]), (True, False, "2028-11"))
        self.assertEqual(pair(rev, years), (28.04, 29.47))

    def test_no_row_has_moved(self):
        rev = rows(26.61, 23.77, 28.04, 26.61)
        years = fiscal_years(info("2026-11-27", 26.64), ANNUAL, rev)
        self.assertEqual((years["rows_late"], pair(rev, years)), (True, (28.04, None)))


if __name__ == "__main__":
    unittest.main()
