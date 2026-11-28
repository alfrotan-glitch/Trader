#!/usr/bin/env python3
"""Tests for the TRADER evidence-loading module (Phase 1/2 audit)."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_TOOLS = ROOT / 'tools'
if str(_TOOLS) not in sys.path:
    sys.path.insert(0, str(_TOOLS))

from robustness import evidence  # noqa: E402


class TestEquityLoading(unittest.TestCase):
    def test_load_equity_csv(self):
        p = ROOT / 'reports' / 'xauusd-default-2026-real-ticks' / 'equity' / 'M5_2026-08.csv'
        rows = evidence.load_equity_csv(p)
        self.assertGreater(len(rows), 100)
        self.assertEqual(len(rows[0]), 4)          # (time, balance, equity, min_equity)
        self.assertLess(rows[0][0], rows[-1][0])   # sorted

    def test_load_equity_csv_missing(self):
        with self.assertRaises(ValueError):
            evidence.load_equity_csv(Path('/nonexistent/x.csv'))

    def test_load_equity_csv_bad_header(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'bad.csv'
            p.write_text('a,b,c\n1,2,3\n', encoding='utf-8')
            with self.assertRaises(ValueError):
                evidence.load_equity_csv(p)

    def test_load_equity_series(self):
        p = ROOT / 'reports' / 'xauusd-default-2026-real-ticks' / 'equity' / 'M5_2026-08.csv'
        series = evidence.load_equity_series(p)
        self.assertEqual(len(series[0]), 2)        # (time, equity)

    def test_load_report_equity_dir(self):
        d = ROOT / 'reports' / 'xauusd-default-2026-real-ticks' / 'equity'
        out = evidence.load_report_equity_dir(d, period='M5')
        self.assertEqual(len(out), 9)              # 9 M5 months in 2026
        for k, v in out.items():
            self.assertTrue(k.startswith('M5_'))
            self.assertIsNone(v['error'])


class TestResultsLoading(unittest.TestCase):
    def test_load_results_csv(self):
        p = ROOT / 'reports' / 'xauusd-default-2026-real-ticks' / 'results.csv'
        rows = evidence.load_results_csv(p)
        self.assertEqual(len(rows), 18)             # 9 M1 + 9 M5
        r = rows[0]
        self.assertIn('period', r)
        self.assertIn('net_profit', r)

    def test_load_results_csv_missing(self):
        with self.assertRaises(ValueError):
            evidence.load_results_csv(Path('/nonexistent/x.csv'))


class TestPlans(unittest.TestCase):
    def test_load_plan(self):
        p = ROOT / 'reports' / 'xauusd-default-2026-real-ticks' / 'plan.json'
        plan = evidence.load_plan(p)
        self.assertEqual(plan['symbol'], 'XAUUSDm')
        self.assertEqual(plan['model'], 'real')
        self.assertEqual(len(plan['runs']), 18)

    def test_load_plan_missing_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'plan.json'
            p.write_text('{"name": "x"}', encoding='utf-8')
            with self.assertRaises(ValueError):
                evidence.load_plan(p)

    def test_plan_run_status(self):
        p = ROOT / 'reports' / 'xauusd-default-2026-real-ticks' / 'plan.json'
        plan = evidence.load_plan(p)
        st = evidence.plan_run_status(plan)
        self.assertEqual(st['runs'], 18)
        self.assertEqual(st['by_status'], {'done': 18})
        self.assertEqual(st['missing'], [])


class TestAggregation(unittest.TestCase):
    def test_aggregate_equity_series(self):
        a = [(_t(1), 100.0), (_t(2), 101.0)]
        b = [(_t(3), 102.0), (_t(4), 103.0)]
        stitched = evidence.aggregate_equity_series([a, b], 100.0)
        self.assertEqual(len(stitched), 4)
        self.assertEqual(stitched[-1][1], 103.0)

    def test_equity_discontinuity_check(self):
        import datetime as dt
        series = [(dt.datetime(2026, 1, 1), 1000.0),
                  (dt.datetime(2026, 1, 2), 1000.0),
                  (dt.datetime(2026, 1, 3), 800.0)]   # 20% drop
        flags = evidence.equity_discontinuity_check(series, tolerance_pct=1.0)
        self.assertEqual(len(flags), 1)
        self.assertAlmostEqual(flags[0]['drop_pct'], 20.0, places=2)

    def test_equity_discontinuity_small_moves_ok(self):
        import datetime as dt
        series = [(dt.datetime(2026, 1, 1), 1000.0),
                  (dt.datetime(2026, 1, 2), 999.0)]
        self.assertEqual(evidence.equity_discontinuity_check(series, tolerance_pct=1.0), [])


def _t(day):
    import datetime as dt
    return dt.datetime(2026, 1, day)


if __name__ == '__main__':
    unittest.main()
