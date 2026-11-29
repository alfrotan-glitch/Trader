#!/usr/bin/env python3
"""Tests for the TRADER robustness forensics module (Phase 3)."""
from __future__ import annotations

import datetime as dt
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_TOOLS = ROOT / 'tools'
if str(_TOOLS) not in sys.path:
    sys.path.insert(0, str(_TOOLS))

from robustness import forensics  # noqa: E402


def _rec(ticket, direction, entry_h, exit_h, net, **kw):
    t0 = dt.datetime(2026, 8, 3, entry_h)
    t1 = dt.datetime(2026, 8, 3, exit_h)
    base = {'ticket': ticket, 'direction': direction, 'entry_time': t0,
            'entry_price': 4600.0, 'volume': 0.01, 'exit_time': t1,
            'exit_price': 4600.0 + net * 10, 'net_profit_usd': net}
    base.update(kw)
    return base


class TestForensics(unittest.TestCase):
    def setUp(self):
        self.records = [
            _rec(1, 'BUY', 10, 12, 20.0, exit_reason='sl', exit_comment='sl',
                 signal_score=6.5, atr_closed=10.0, mfe_points=30.0, mae_points=15.0,
                 adverse_sl_gap_price=0.0),
            _rec(2, 'SELL', 14, 15, -20.0, exit_reason='sl', exit_comment='sl',
                 signal_score=5.5, atr_closed=12.0, mfe_points=5.0, mae_points=35.0,
                 adverse_sl_gap_price=50.9),
            _rec(3, 'BUY', 16, 18, 15.0, exit_reason='tp', exit_comment='tp',
                 signal_score=7.0, atr_closed=8.0),
        ]

    def test_analyze_trades_structure(self):
        r = forensics.analyze_trades(self.records)
        self.assertEqual(r['trades'], 3)
        self.assertAlmostEqual(r['summary']['net_usd'], 15.0, places=2)
        self.assertIn('entry_exit_quality', r)
        self.assertIn('direction_performance', r)
        self.assertIn('session_performance', r)
        self.assertIn('stop_efficiency', r)
        self.assertIn('position_duration', r)
        self.assertIn('exposure_and_sizing', r)
        self.assertIn('exceptional_trades', r)
        self.assertIn('loss_clustering', r)

    def test_direction_performance(self):
        r = forensics.analyze_trades(self.records)
        self.assertEqual(r['direction_performance']['BUY']['trades'], 2)
        self.assertEqual(r['direction_performance']['SELL']['trades'], 1)
        self.assertAlmostEqual(r['direction_performance']['BUY']['net_usd'], 35.0, places=2)
        self.assertAlmostEqual(r['direction_performance']['SELL']['net_usd'], -20.0, places=2)

    def test_entry_exit_quality(self):
        r = forensics.analyze_trades(self.records)
        q = r['entry_exit_quality']
        self.assertEqual(q['trades'], 3)
        self.assertAlmostEqual(q['signal_score_mean'], 6.33, places=2)
        self.assertEqual(q['sl_exits'], 2)
        # one of the two sl exits is profitable (trade 1)
        self.assertAlmostEqual(q['sl_exits_profitable_share_pct'], 50.0, places=2)

    def test_session_performance(self):
        r = forensics.analyze_trades(self.records)
        sp = r['session_performance']
        # entries at 10, 14, 16 UTC -> london, ny_overlap, ny_overlap
        self.assertIn('london', sp)
        self.assertIn('ny_overlap', sp)
        self.assertEqual(sp['london']['trades'], 1)
        self.assertEqual(sp['ny_overlap']['trades'], 2)

    def test_regime_performance(self):
        r = forensics.analyze_trades(self.records)
        reg = r['regime_performance']
        self.assertTrue(reg['available'])
        # 3 trades: ATRs 10, 12, 8; median = 10 -> low: atr<=10 (10,8), high: atr>10 (12)
        self.assertEqual(reg['low_volatility']['trades'], 2)
        self.assertEqual(reg['high_volatility']['trades'], 1)

    def test_regime_performance_without_atr(self):
        recs = [_rec(1, 'BUY', 10, 11, 5.0)]
        r = forensics.analyze_trades(recs)
        self.assertFalse(r['regime_performance']['available'])

    def test_stop_efficiency(self):
        r = forensics.analyze_trades(self.records)
        se = r['stop_efficiency']
        self.assertEqual(se['losing_trades'], 1)
        self.assertEqual(se['sl_exit_share_pct'], 100.0)
        # one adverse gap flag (trade 2, gap 50.9 > 1.0)
        self.assertEqual(se['adverse_gap_flag_count'], 1)
        self.assertEqual(se['adverse_gap_flags'][0]['ticket'], 2)

    def test_position_duration(self):
        r = forensics.analyze_trades(self.records)
        pd = r['position_duration']
        self.assertEqual(pd['trades_with_duration'], 3)
        # durations: 2h, 1h, 2h
        self.assertAlmostEqual(pd['mean_hours'], 1.6667, places=3)

    def test_exposure_and_sizing(self):
        r = forensics.analyze_trades(self.records)
        es = r['exposure_and_sizing']
        self.assertEqual(es['trades'], 3)
        self.assertEqual(es['volume_min'], 0.01)
        self.assertEqual(es['volume_max'], 0.01)
        self.assertEqual(es['min_lot_share_pct'], 100.0)
        # notional = 4600 * 0.01 * 100 oz = 4600 USD
        self.assertAlmostEqual(es['mean_notional_usd'], 4600.0, places=2)

    def test_exceptional_trades(self):
        r = forensics.analyze_trades(self.records)
        et = r['exceptional_trades']
        self.assertEqual(len(et['top_winners']), 2)      # 2 winners available
        self.assertEqual(et['top_winners'][0]['net_profit_usd'], 20.0)
        self.assertEqual(et['top_losers'][0]['net_profit_usd'], -20.0)

    def test_normalize_requires_net_profit(self):
        with self.assertRaises(ValueError):
            forensics.normalize_records([{'ticket': 1}])

    def test_analyze_trades_empty(self):
        r = forensics.analyze_trades([])
        self.assertEqual(r['trades'], 0)
        self.assertIsNone(r['summary']['net_usd'])

    def test_load_diagnostic_csv_schema_mismatch(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'bad.csv'
            p.write_text('a,b,c\n1,2,3\n', encoding='utf-8')
            with self.assertRaises(ValueError):
                forensics.load_diagnostic_csv(p)

    def test_load_diagnostic_csv_missing_file(self):
        with self.assertRaises(ValueError):
            forensics.load_diagnostic_csv(Path('/nonexistent/x.csv'))


if __name__ == '__main__':
    unittest.main()
