#!/usr/bin/env python3
"""Tests for the TRADER robustness metrics module (Phase 1/3/5 analysis)."""
from __future__ import annotations

import datetime as dt
import math
import unittest

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_TOOLS = ROOT / 'tools'
if str(_TOOLS) not in sys.path:
    sys.path.insert(0, str(_TOOLS))

from robustness import metrics  # noqa: E402


def _series(start, values, step_hours=1):
    t = start
    out = []
    for v in values:
        out.append((t, v))
        t += dt.timedelta(hours=step_hours)
    return out


class TestMetricsEquity(unittest.TestCase):
    def test_max_drawdown_monotonic_up_is_zero(self):
        eq = _series(dt.datetime(2026, 1, 1), [100.0, 101.0, 102.0, 103.0])
        self.assertEqual(metrics.max_equity_drawdown_pct(eq), 0.0)

    def test_max_drawdown_known_value(self):
        # peak 100, trough 80 -> 20% drawdown
        eq = _series(dt.datetime(2026, 1, 1), [100.0, 90.0, 80.0, 95.0])
        self.assertAlmostEqual(metrics.max_equity_drawdown_pct(eq), 20.0, places=6)

    def test_max_drawdown_recovery_then_new_peak(self):
        # peak 100 -> 80 (20%) -> 110 -> 99 (10%) -> max is 20%
        eq = _series(dt.datetime(2026, 1, 1), [100.0, 80.0, 110.0, 99.0])
        self.assertAlmostEqual(metrics.max_equity_drawdown_pct(eq), 20.0, places=6)

    def test_max_drawdown_empty_and_degenerate(self):
        self.assertIsNone(metrics.max_equity_drawdown_pct([]))
        self.assertEqual(metrics.max_equity_drawdown_pct(_series(dt.datetime(2026, 1, 1), [50.0])), 0.0)

    def test_return_pct(self):
        eq = _series(dt.datetime(2026, 1, 1), [3000.0, 3300.0])
        self.assertAlmostEqual(metrics.equity_return_pct(eq, 3000.0), 10.0, places=6)

    def test_return_pct_invalid_inputs(self):
        self.assertIsNone(metrics.equity_return_pct([], 3000.0))
        self.assertIsNone(metrics.equity_return_pct(_series(dt.datetime(2026, 1, 1), [3000.0]), 0.0))

    def test_annualized_return(self):
        # 100 -> 110 over exactly one tropical year = 10% annualized
        start = dt.datetime(2026, 1, 1)
        eq = [(start, 100.0), (start + dt.timedelta(days=365.25), 110.0)]
        self.assertAlmostEqual(metrics.equity_annualized_return_pct(eq, 100.0), 10.0, places=4)

    def test_sharpe_positive_series(self):
        # steady positive hourly returns: positive Sharpe
        eq = _series(dt.datetime(2026, 1, 1), [100.0 + i for i in range(50)])
        sharpe = metrics.sharpe_ratio(eq)
        self.assertIsNotNone(sharpe)
        self.assertGreater(sharpe, 0)

    def test_sharpe_degenerate(self):
        self.assertIsNone(metrics.sharpe_ratio([]))
        self.assertIsNone(metrics.sharpe_ratio(_series(dt.datetime(2026, 1, 1), [100.0, 100.0])))

    def test_recovery_factor(self):
        # net +20, max DD 20% of peak 100 -> RF = 20 / 20 = 1.0
        eq = _series(dt.datetime(2026, 1, 1), [100.0, 80.0, 120.0])
        self.assertAlmostEqual(metrics.recovery_factor(eq), 1.0, places=6)

    def test_recovery_factor_no_drawdown(self):
        eq = _series(dt.datetime(2026, 1, 1), [100.0, 101.0, 102.0])
        self.assertIsNone(metrics.recovery_factor(eq))

    def test_volatility_positive(self):
        eq = _series(dt.datetime(2026, 1, 1),
                     [100.0 + (10 if i % 2 else -10) for i in range(60)])
        vol = metrics.equity_volatility_pct(eq)
        self.assertIsNotNone(vol)
        self.assertGreater(vol, 0)


class TestMetricsTrades(unittest.TestCase):
    def test_trade_stats_basic(self):
        st = metrics.trade_stats([10, -5, 12, -3])
        self.assertEqual(st['trades'], 4)
        self.assertAlmostEqual(st['net_usd'], 14.0, places=2)
        self.assertAlmostEqual(st['gross_profit'], 22.0, places=2)
        self.assertAlmostEqual(st['gross_loss'], 8.0, places=2)
        self.assertAlmostEqual(st['profit_factor'], 2.75, places=4)
        self.assertAlmostEqual(st['win_rate_pct'], 50.0, places=2)

    def test_trade_stats_empty(self):
        st = metrics.trade_stats([])
        self.assertEqual(st['trades'], 0)
        self.assertIsNone(st['profit_factor'])

    def test_trade_stats_all_wins(self):
        st = metrics.trade_stats([1, 2, 3])
        self.assertIsNone(st['profit_factor'])       # no losses -> None, not inf

    def test_profit_factor_and_expectancy(self):
        self.assertAlmostEqual(metrics.profit_factor([10, -4]), 2.5, places=6)
        self.assertAlmostEqual(metrics.expectancy([10, -4]), 3.0, places=6)
        self.assertIsNone(metrics.profit_factor([]))

    def test_max_consecutive_losses(self):
        self.assertEqual(metrics.max_consecutive_losses([1, -1, -1, 1, -1, -1, -1, 1]), 3)
        self.assertEqual(metrics.max_consecutive_losses([1, 2, 3]), 0)

    def test_loss_clustering(self):
        pls = [1, -1, -1, 1, -1, 1, -1, -1, -1]
        lc = metrics.loss_clustering(pls)
        self.assertEqual(lc['losing_trades'], 6)
        self.assertEqual(lc['max_run'], 3)
        self.assertEqual(lc['run_length_counts'], {'1': 1, '2': 1, '3': 1})

    def test_top_trade_concentration(self):
        pls = [100, 1, 1, 1, -10, -10]
        tc = metrics.top_trade_concentration(pls, top_n=1)
        self.assertAlmostEqual(tc['top_sum_usd'], 100.0, places=2)
        # total = 83; top1 share = 100/83
        self.assertAlmostEqual(tc['share_pct'], 100.0 * 100.0 / 83.0, places=2)

    def test_top_trade_concentration_degenerate(self):
        tc = metrics.top_trade_concentration([-1, -2])
        self.assertIsNone(tc['share_pct'])

    def test_quantile_interpolation(self):
        self.assertAlmostEqual(metrics.quantile([1, 2, 3, 4], 0.5), 2.5, places=6)
        self.assertAlmostEqual(metrics.quantile([1, 2, 3, 4], 0.0), 1.0, places=6)
        self.assertAlmostEqual(metrics.quantile([1, 2, 3, 4], 1.0), 4.0, places=6)
        self.assertIsNone(metrics.quantile([], 0.5))

    def test_nan_inf_dropped(self):
        st = metrics.trade_stats([10, float('nan'), -5, float('inf'), 12])
        self.assertEqual(st['trades'], 3)
        self.assertAlmostEqual(st['net_usd'], 17.0, places=2)


if __name__ == '__main__':
    unittest.main()
