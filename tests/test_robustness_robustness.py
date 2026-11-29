#!/usr/bin/env python3
"""Tests for the TRADER robustness validation module (Phase 5)."""
from __future__ import annotations

import datetime as dt
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_TOOLS = ROOT / 'tools'
if str(_TOOLS) not in sys.path:
    sys.path.insert(0, str(_TOOLS))

from robustness import robustness  # noqa: E402


class TestChronologicalSplit(unittest.TestCase):
    def test_split_keeps_chronology(self):
        vals = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
        train, test = robustness.split_chronological(vals, 0.7)
        self.assertEqual(train, vals[:7])
        self.assertEqual(test, vals[7:])

    def test_split_empty(self):
        self.assertEqual(robustness.split_chronological([]), ([], []))


class TestWalkForward(unittest.TestCase):
    def test_walk_forward_expanding_window(self):
        vals = [1.0, 2.0, -1.0, 3.0, 0.5, -2.0, 4.0, 1.0, -0.5, 2.0, 1.5, -1.0, 3.0]
        wf = robustness.walk_forward(vals)
        # initial_train=12 -> one test period (index 12)
        self.assertEqual(len(wf), 1)
        self.assertEqual(wf[0]['test_period_index'], 12)
        self.assertEqual(wf[0]['train_periods'], 12)

    def test_walk_forward_short_series_adapts(self):
        vals = [1.0, 2.0, -1.0, 3.0, 0.5, -2.0, 4.0, 1.0, -0.5]
        wf = robustness.walk_forward(vals)
        # 9 periods: initial_train reduced to max(6, 4) = 6 -> 3 test periods
        self.assertEqual(len(wf), 3)

    def test_walk_forward_empty(self):
        self.assertEqual(robustness.walk_forward([]), [])


class TestBlockBootstrap(unittest.TestCase):
    def test_bootstrap_trades_preserves_total_scale(self):
        pls = [10, -5, 12, -3, 8, -6, 15, -4, 9, -2, 11, -7, 14, -1, 13]
        res = robustness.block_bootstrap_trades(pls, n_sims=200, block_size=3)
        self.assertTrue(res['available'])
        self.assertEqual(res['n_trades'], 15)
        self.assertAlmostEqual(res['observed_total_usd'], sum(pls), places=2)
        self.assertGreaterEqual(res['observed_percentile'], 0.0)
        self.assertLessEqual(res['observed_percentile'], 100.0)

    def test_bootstrap_deterministic_with_seed(self):
        pls = [10, -5, 12, -3, 8, -6, 15, -4]
        a = robustness.block_bootstrap_trades(pls, n_sims=100, seed=42)
        b = robustness.block_bootstrap_trades(pls, n_sims=100, seed=42)
        self.assertEqual(a['pct50_total_usd'], b['pct50_total_usd'])

    def test_bootstrap_empty(self):
        res = robustness.block_bootstrap_trades([])
        self.assertFalse(res['available'])

    def test_bootstrap_equity(self):
        changes = [1.0, -0.5, 2.0, -1.0, 1.5, 0.5, -2.0, 3.0] * 10
        res = robustness.block_bootstrap_equity(changes, n_sims=200, block_size=24)
        self.assertTrue(res['available'])
        self.assertGreaterEqual(res['probability_of_negative_final_pct'], 0.0)


class TestStressTests(unittest.TestCase):
    def test_cost_stress(self):
        pls = [10, -5, 12, -3]
        res = robustness.cost_stress(pls, cost_per_trade=1.0, multiples=(1.0, 2.0))
        self.assertTrue(res['available'])
        # at 2x cost, each trade loses an extra 1.0
        self.assertAlmostEqual(res['scenarios']['2x']['net_usd'], sum(pls) - 4.0, places=2)

    def test_execution_delay_total_unchanged(self):
        pls = [10, -5, 12, -3, 8]
        res = robustness.execution_delay(pls, delays=(1, 2))
        for k, sc in res['scenarios'].items():
            self.assertAlmostEqual(sc['total_usd'], sum(pls), places=2)

    def test_gap_adverse_execution(self):
        pls = [10, -5, 12, -3, 8]
        res = robustness.gap_adverse_execution(pls, gap_scenarios=(10.0,), n_affected=2)
        sc = res['scenarios']['10']
        # the 2 worst trades (-5, -3) lose an extra 10 each
        self.assertAlmostEqual(sc['net_usd'], sum(pls) - 20.0, places=2)

    def test_risk_of_ruin(self):
        pls = [10, -5, 12, -3, 8, -6, 15, -4]
        res = robustness.risk_of_ruin(pls, initial_capital=1000.0, ruin_threshold_pct=20.0)
        self.assertTrue(res['available'])
        self.assertGreaterEqual(res['ruin_probability_pct'], 0.0)
        self.assertLessEqual(res['ruin_probability_pct'], 100.0)
        self.assertEqual(len(res['assumptions']), 3)      # documented assumptions

    def test_risk_of_ruin_degenerate(self):
        self.assertFalse(robustness.risk_of_ruin([], 1000.0)['available'])
        self.assertFalse(robustness.risk_of_ruin([1, 2], 0.0)['available'])

    def test_parameter_stability(self):
        def fn(p, returns):
            return p * sum(returns)
        res = robustness.parameter_stability([1.0, 2.0, 3.0], [0.1, 0.2, 0.3], fn)
        self.assertTrue(res['stable'])
        self.assertEqual(len(res['grid']), 3)


class TestEquityDrawdownDistribution(unittest.TestCase):
    def test_distribution_percentiles(self):
        # Rising then falling equity: drawdown grows after the peak.
        eq = [(dt.datetime(2026, 1, 1), 100.0),
              (dt.datetime(2026, 1, 2), 120.0),
              (dt.datetime(2026, 1, 3), 110.0),
              (dt.datetime(2026, 1, 4), 90.0)]
        res = robustness.equity_drawdown_distribution(eq)
        self.assertTrue(res['available'])
        self.assertEqual(res['max_drawdown_usd'], 30.0)   # peak 120 -> 90
        self.assertIn('pct50_drawdown_usd', res)
        self.assertIn('pct95_drawdown_usd', res)

    def test_empty_series(self):
        self.assertFalse(robustness.equity_drawdown_distribution([])['available'])


class TestRobustnessReport(unittest.TestCase):
    def test_report_structure(self):
        periods = [5.0, -3.0, 8.0, 2.0, -5.0, 12.0, 4.0, -2.0, 9.0, 6.0, -4.0, 7.0]
        trades = [10, -5, 12, -3, 8, -6, 15, -4, 9, -2, 11, -7]
        eq = [(dt.datetime(2026, 1, 1), 100.0), (dt.datetime(2026, 1, 2), 110.0)]
        rep = robustness.robustness_report(periods, trades,
                                           cost_per_trade=0.5, initial_capital=3000.0,
                                           equity_series=eq)
        self.assertIn('chronological_split', rep)
        self.assertIn('walk_forward', rep)
        self.assertIn('block_bootstrap_trades', rep)
        self.assertIn('equity_drawdown_distribution', rep)
        self.assertTrue(rep['equity_drawdown_distribution']['available'])
        self.assertIn('cost_stress', rep)
        self.assertIn('execution_delay', rep)
        self.assertIn('gap_adverse_execution', rep)
        self.assertIn('risk_of_ruin', rep)

    def test_report_empty_inputs(self):
        rep = robustness.robustness_report([], [])
        self.assertFalse(rep['block_bootstrap_trades']['available'])
        self.assertFalse(rep['risk_of_ruin']['available'])


if __name__ == '__main__':
    unittest.main()
