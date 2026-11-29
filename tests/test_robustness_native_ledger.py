#!/usr/bin/env python3
"""Tests for the native MT5 deal-ledger parser (Phase 3/5 trade-level evidence).

The parser turns a native Strategy Tester HTML report into a per-trade
ledger by pairing ``in``/``out`` deal rows. These tests use a synthetic
report fixture (the same 13-column deal-table structure the native report
uses) and verify pairing, P&L, cost columns, ordering and fail-closed
behaviour on malformed ledgers.
"""
from __future__ import annotations

import unittest
from pathlib import Path

from tools.robustness import evidence


def _deal_row(num, time, type_, magic, io, order, vol, price, sl, tp,
              profit, commission, swap):
    cells = [str(num), time, type_, str(magic), io, str(order), str(vol),
             str(price), str(sl), str(tp), str(profit), str(commission), str(swap)]
    return '<tr>' + ''.join(f'<td>{c}</td>' for c in cells) + '</tr>'


def _report(rows: list[str]) -> str:
    return '<html><body><table>' + ''.join(rows) + '</table></body></html>'


class TestNativeDealLedger(unittest.TestCase):
    def _write(self, rows: list[str]) -> Path:
        import tempfile
        fd, path = tempfile.mkstemp(suffix='.htm')
        import os
        os.close(fd)
        Path(path).write_text(_report(rows), encoding='utf-8')
        self.addCleanup(lambda: Path(path).unlink(missing_ok=True))
        return Path(path)

    def test_pairs_in_out_rows_into_trades(self):
        rows = [
            _deal_row(1, '2026.08.01 10:15', 'BUY', 6926268, 'in', 1001, 0.01,
                      4600.0, 4580.0, 4620.0, 0.0, 0.0, 0.0),
            _deal_row(2, '2026.08.01 10:30', 'BUY', 6926268, 'out', 1001, 0.01,
                      4610.0, 4580.0, 4620.0, 10.0, -0.5, -0.2),
            _deal_row(3, '2026.08.01 14:00', 'SELL', 6926268, 'in', 1002, 0.01,
                      4620.0, 4640.0, 4600.0, 0.0, 0.0, 0.0),
            _deal_row(4, '2026.08.01 14:20', 'SELL', 6926268, 'out', 1002, 0.01,
                      4615.0, 4640.0, 4600.0, -5.0, -0.5, -0.2),
        ]
        ledger = evidence.parse_native_deal_ledger(self._write(rows))
        self.assertEqual(len(ledger), 2)
        t0 = ledger[0]
        self.assertEqual(t0['ticket'], 1001)
        self.assertEqual(t0['direction'], 'BUY')
        self.assertEqual(t0['entry_price'], 4600.0)
        self.assertEqual(t0['exit_price'], 4610.0)
        self.assertEqual(t0['net_profit_usd'], 10.0)
        # Commission/swap are stored signed (costs are negative); the cost
        # computation in the robustness phase applies abs().
        self.assertAlmostEqual(t0['commission_usd'], -0.5)
        self.assertAlmostEqual(t0['swap_usd'], -0.2)
        self.assertEqual(ledger[1]['direction'], 'SELL')
        self.assertEqual(ledger[1]['net_profit_usd'], -5.0)

    def test_orders_by_entry_time(self):
        rows = [
            _deal_row(1, '2026.08.02 09:00', 'BUY', 1, 'in', 2001, 0.01, 1.0, 0.9, 1.1, 0, 0, 0),
            _deal_row(2, '2026.08.02 09:10', 'BUY', 1, 'out', 2001, 0.01, 1.1, 0.9, 1.1, 5, 0, 0),
            _deal_row(3, '2026.08.01 09:00', 'SELL', 1, 'in', 2002, 0.01, 2.0, 2.1, 1.9, 0, 0, 0),
            _deal_row(4, '2026.08.01 09:10', 'SELL', 1, 'out', 2002, 0.01, 1.9, 2.1, 1.9, 3, 0, 0),
        ]
        ledger = evidence.parse_native_deal_ledger(self._write(rows))
        self.assertEqual([r['ticket'] for r in ledger], [2002, 2001])

    def test_instant_in_out_trade(self):
        rows = [
            _deal_row(1, '2026.08.01 10:15', 'BUY', 1, 'in/out', 3001, 0.01,
                      4600.0, 4580.0, 4620.0, 7.0, -0.5, 0.0),
        ]
        # A single in/out row is a valid instant trade; add a second for the
        # minimum-ledger check by pairing with another instant trade.
        rows.append(_deal_row(2, '2026.08.01 11:00', 'SELL', 1, 'in/out', 3002,
                              0.01, 4610.0, 4630.0, 4590.0, -3.0, -0.5, 0.0))
        ledger = evidence.parse_native_deal_ledger(self._write(rows))
        self.assertEqual(len(ledger), 2)
        self.assertEqual(ledger[0]['net_profit_usd'], 7.0)
        self.assertEqual(ledger[1]['net_profit_usd'], -3.0)

    def test_unpaired_in_row_raises(self):
        rows = [
            _deal_row(1, '2026.08.01 10:15', 'BUY', 1, 'in', 4001, 0.01, 1.0, 0.9, 1.1, 0, 0, 0),
        ]
        with self.assertRaises(ValueError):
            evidence.parse_native_deal_ledger(self._write(rows))

    def test_unpaired_out_row_raises(self):
        rows = [
            _deal_row(1, '2026.08.01 10:15', 'BUY', 1, 'out', 4002, 0.01, 1.0, 0.9, 1.1, 5, 0, 0),
        ]
        with self.assertRaises(ValueError):
            evidence.parse_native_deal_ledger(self._write(rows))

    def test_mismatched_order_tickets_raise(self):
        rows = [
            _deal_row(1, '2026.08.01 10:15', 'BUY', 1, 'in', 5001, 0.01, 1.0, 0.9, 1.1, 0, 0, 0),
            _deal_row(2, '2026.08.01 10:20', 'BUY', 1, 'out', 5002, 0.01, 1.1, 0.9, 1.1, 5, 0, 0),
        ]
        with self.assertRaises(ValueError):
            evidence.parse_native_deal_ledger(self._write(rows))

    def test_missing_report_raises(self):
        with self.assertRaises(ValueError):
            evidence.parse_native_deal_ledger(Path('/nonexistent/report.htm'))

    def test_malformed_time_raises(self):
        rows = [
            _deal_row(1, 'not-a-time', 'BUY', 1, 'in', 6001, 0.01, 1.0, 0.9, 1.1, 0, 0, 0),
            _deal_row(2, '2026.08.01 10:20', 'BUY', 1, 'out', 6001, 0.01, 1.1, 0.9, 1.1, 5, 0, 0),
        ]
        with self.assertRaises(ValueError):
            evidence.parse_native_deal_ledger(self._write(rows))


if __name__ == '__main__':
    unittest.main()
