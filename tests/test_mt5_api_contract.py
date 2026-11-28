"""Functional contract tests for the MetaTrader5 API usage in the one-click path.

Uses a STRICT mock of the MetaTrader5 module: only the official API surface is
implemented; any other attribute access raises AttributeError exactly like the
real package ("module 'MetaTrader5' has no attribute 'X'"). This catches calls
to nonexistent methods (the copy_rates defect) at RUNTIME, not just in source.

Covers the one-click execution path's API calls: initialize/shutdown,
terminal_info, account_info, positions_total, orders_total (DEMO verification)
and symbols_get/symbol_info/copy_rates_range/last_error (symbol + history
resolution), including None / empty / short / uncovered history and bounded
retries.
"""
from __future__ import annotations

import datetime as dt
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
_TOOLS = ROOT / 'tools'
if str(_TOOLS) not in sys.path:
    sys.path.insert(0, str(_TOOLS))

import auto_nyao_stop_recovery as sr  # noqa: E402
import run_tester  # noqa: E402


class _Obj:
    def __init__(self, **kw):
        self.__dict__.update(kw)


def _bars(n, start_ts):
    # Faithful to the official copy_rates_range return: an array of
    # (time, open, high, low, close, tick_volume, spread, real_volume) tuples.
    return [(start_ts + i * 300, 1.0, 2.0, 0.5, 1.5, 10, 0, 0)
            for i in range(n)]


def _xau_info(digits=2, point='0.01', min_lot=0.01):
    return _Obj(digits=digits, point=point, min_lot=min_lot, volume_min=0.01,
                trade_stops_level=100, enabled=True, visible=True)


class StrictMT5Mock:
    """Only the official MetaTrader5 API surface used by the one-click path.

    Anything else raises AttributeError - mirroring the real package, which
    caused the native defect: module 'MetaTrader5' has no attribute 'copy_rates'.
    """

    TIMEFRAME_M5 = 1

    def __init__(self, symbols=None, symbol_infos=None, history_queue=None,
                 history_default=None, account=None, terminal=None,
                 last_error=(0, 'No error')):
        self.symbols = symbols if symbols is not None else []
        self.symbol_infos = symbol_infos or {}
        self.history_queue = list(history_queue or [])
        self.history_default = history_default
        self.account = account or _Obj(server='WMMarkets-Demo', trade_mode=0,
                                       login=10001, currency='USD', leverage=100,
                                       balance=3000.0, equity=3000.0)
        self.terminal = terminal or _Obj(path='', data_path='')
        self.last_error_value = last_error
        self.initialize_calls = 0
        self.shutdown_calls = 0
        self.history_calls = []

    def __getattr__(self, name):
        raise AttributeError(f"module 'MetaTrader5' has no attribute '{name}'")

    def initialize(self, path=None, login=None, password=None, server=None,
                   timeout=None, port=None):
        self.initialize_calls += 1
        return True

    def shutdown(self):
        self.shutdown_calls += 1
        return True

    def last_error(self):
        return self.last_error_value

    def terminal_info(self):
        return self.terminal

    def account_info(self):
        return self.account

    def positions_total(self):
        return 0

    def orders_total(self):
        return 0

    def symbols_get(self, group=None):
        return self.symbols

    def symbol_info(self, symbol):
        return self.symbol_infos.get(symbol)

    def copy_rates_range(self, symbol, timeframe, date_from, date_to):
        self.history_calls.append({'symbol': symbol, 'timeframe': timeframe,
                                   'from': date_from, 'to': date_to})
        if self.history_queue:
            return self.history_queue.pop(0)
        return self.history_default


class MetaTrader5ApiContractTests(unittest.TestCase):
    def setUp(self):
        self._saved = sys.modules.get('MetaTrader5')

    def tearDown(self):
        if self._saved is not None:
            sys.modules['MetaTrader5'] = self._saved
        else:
            sys.modules.pop('MetaTrader5', None)

    def _install(self, mock):
        sys.modules['MetaTrader5'] = mock
        return mock

    def _window(self):
        # A one-day window: 500 M5 bars (300 s apart) span it comfortably.
        return dt.datetime(2026, 8, 1), dt.datetime(2026, 8, 2)

    def _start_ts(self):
        return dt.datetime(2026, 8, 1, tzinfo=dt.timezone.utc).timestamp()

    # ------------------------------------------------------------ strictness

    def test_strict_mock_rejects_nonexistent_copy_rates(self):
        mock = StrictMT5Mock()
        self.assertFalse(hasattr(mock, 'copy_rates'))
        with self.assertRaises(AttributeError) as ctx:
            mock.copy_rates('XAUUSD', 1, dt.datetime.now(), dt.datetime.now())
        self.assertIn("no attribute 'copy_rates'", str(ctx.exception))

    # ------------------------------------------------------------ happy path

    def test_resolve_uses_copy_rates_range_with_utc_datetimes(self):
        from_dt, to_dt = self._window()
        mock = self._install(StrictMT5Mock(
            symbols=[_Obj(name='XAUUSD')],
            symbol_infos={'XAUUSD': _xau_info()},
            history_default=_bars(500, int(self._start_ts()))))
        symbol, candidates, history, env = run_tester.resolve_xau_symbol(
            Path('terminal64.exe'), from_dt, to_dt)
        self.assertEqual(symbol, 'XAUUSD')
        self.assertEqual(history, 500)
        self.assertEqual(len(mock.history_calls), 1)          # no copy_rates call
        call = mock.history_calls[0]
        self.assertEqual(call['symbol'], 'XAUUSD')
        self.assertEqual(call['timeframe'], StrictMT5Mock.TIMEFRAME_M5)
        for arg in (call['from'], call['to']):                # UTC-aware datetimes
            self.assertIsNotNone(arg.tzinfo)
            self.assertEqual(arg.utcoffset(), dt.timedelta(0))
        self.assertEqual(env['history_bars_m5'], 500)
        self.assertEqual(env['history_attempts'][0]['attempt'], 1)
        # The official return is (time, ...) tuples: bar times must be read
        # by index (no .time attribute exists on tuples/numpy rows).
        self.assertEqual(env['history_first_bar_utc'], '2026.08.01 00:00')
        self.assertEqual(env['history_last_bar_utc'], '2026.08.02 17:35')
        self.assertEqual(env['history_window_utc'], ['2026.08.01 00:00',
                                                     '2026.08.02 00:00'])

    # ------------------------------------------------------------ failure paths

    def test_resolve_handles_none_history_with_last_error(self):
        from_dt, to_dt = self._window()
        mt5_mock = self._install(StrictMT5Mock(
            symbols=[_Obj(name='XAUUSD')], symbol_infos={'XAUUSD': _xau_info()},
            history_default=None, last_error=(10004, 'history not enough')))
        with mock.patch('time.sleep'):
            with self.assertRaises(sr.GuardFailure) as ctx:
                run_tester.resolve_xau_symbol(Path('terminal64.exe'), from_dt, to_dt)
        msg = str(ctx.exception)
        self.assertIn('unavailable after 3 attempts', msg)
        self.assertIn('10004', msg)
        self.assertEqual(len(mt5_mock.history_calls), run_tester.HISTORY_MAX_ATTEMPTS)

    def test_resolve_handles_empty_history(self):
        from_dt, to_dt = self._window()
        mt5_mock = self._install(StrictMT5Mock(
            symbols=[_Obj(name='XAUUSD')], symbol_infos={'XAUUSD': _xau_info()},
            history_default=[]))
        with mock.patch('time.sleep'):
            with self.assertRaises(sr.GuardFailure) as ctx:
                run_tester.resolve_xau_symbol(Path('terminal64.exe'), from_dt, to_dt)
        self.assertIn('unavailable after 3 attempts', str(ctx.exception))
        self.assertEqual(len(mt5_mock.history_calls), run_tester.HISTORY_MAX_ATTEMPTS)

    def test_resolve_handles_insufficient_history(self):
        from_dt, to_dt = self._window()
        mock = self._install(StrictMT5Mock(
            symbols=[_Obj(name='XAUUSD')], symbol_infos={'XAUUSD': _xau_info()},
            history_default=_bars(50, int(self._start_ts()))))
        with self.assertRaises(sr.GuardFailure) as ctx:
            run_tester.resolve_xau_symbol(Path('terminal64.exe'), from_dt, to_dt)
        msg = str(ctx.exception)
        self.assertIn('insufficient', msg)
        self.assertIn('50 M5 bars', msg)

    def test_resolve_history_must_cover_the_window(self):
        from_dt, to_dt = self._window()
        # 200 bars, but they start a day AFTER the window begins: count is fine,
        # coverage is not -> must be rejected with coverage diagnostics.
        late = int(self._start_ts()) + 86400
        mock = self._install(StrictMT5Mock(
            symbols=[_Obj(name='XAUUSD')], symbol_infos={'XAUUSD': _xau_info()},
            history_default=_bars(200, late)))
        with self.assertRaises(sr.GuardFailure) as ctx:
            run_tester.resolve_xau_symbol(Path('terminal64.exe'), from_dt, to_dt)
        msg = str(ctx.exception)
        self.assertIn('does not cover the requested window', msg)
        self.assertIn('first bar', msg)

    def test_resolve_retries_bounded_then_succeeds(self):
        from_dt, to_dt = self._window()
        mt5_mock = self._install(StrictMT5Mock(
            symbols=[_Obj(name='XAUUSD')], symbol_infos={'XAUUSD': _xau_info()},
            history_queue=[None, None, _bars(400, int(self._start_ts()))]))
        with mock.patch('time.sleep'):
            symbol, _, history, env = run_tester.resolve_xau_symbol(
                Path('terminal64.exe'), from_dt, to_dt)
        self.assertEqual(symbol, 'XAUUSD')
        self.assertEqual(history, 400)
        self.assertEqual(len(mt5_mock.history_calls), 3)
        self.assertEqual(len(env['history_attempts']), 3)
        self.assertEqual(env['history_attempts'][0]['bars'], 0)
        self.assertEqual(env['history_attempts'][2]['bars'], 400)

    def test_resolve_ambiguous_specs_blocked(self):
        from_dt, to_dt = self._window()
        mock = self._install(StrictMT5Mock(
            symbols=[_Obj(name='XAUUSD'), _Obj(name='XAUUSD@')],
            symbol_infos={'XAUUSD': _xau_info(digits=2),
                          'XAUUSD@': _xau_info(digits=3)}))
        with self.assertRaises(sr.GuardFailure) as ctx:
            run_tester.resolve_xau_symbol(Path('terminal64.exe'), from_dt, to_dt)
        self.assertIn('AMBIGUOUS XAUUSD SPECS', str(ctx.exception))

    def test_resolve_no_xau_candidates_blocked(self):
        from_dt, to_dt = self._window()
        mock = self._install(StrictMT5Mock(symbols=[_Obj(name='EURUSD')]))
        with self.assertRaises(sr.GuardFailure) as ctx:
            run_tester.resolve_xau_symbol(Path('terminal64.exe'), from_dt, to_dt)
        self.assertIn('not available', str(ctx.exception))

    def test_resolve_no_symbols_blocked(self):
        from_dt, to_dt = self._window()
        mock = self._install(StrictMT5Mock(symbols=[]))
        with self.assertRaises(sr.GuardFailure) as ctx:
            run_tester.resolve_xau_symbol(Path('terminal64.exe'), from_dt, to_dt)
        self.assertIn('no symbols', str(ctx.exception))

    # ------------------------------------------------------------ DEMO verify path

    def test_verify_running_demo_uses_official_api(self):
        terminal, data = Path('C:/MT5/terminal64.exe'), Path('C:/MT5/data')
        mt5_mock = self._install(StrictMT5Mock(
            # terminal_info().path is the installation DIRECTORY (official docs).
            terminal=_Obj(path=str(terminal.parent), data_path=str(data))))
        with mock.patch.object(sr, 'terminal_running', return_value=True):
            login, server = sr.verify_running_demo(terminal, data)
        self.assertEqual((login, server), (10001, 'WMMarkets-Demo'))
        self.assertEqual(mt5_mock.initialize_calls, 1)
        self.assertEqual(mt5_mock.shutdown_calls, 1)

    def test_verify_running_demo_rejects_real_account(self):
        terminal, data = Path('C:/MT5/terminal64.exe'), Path('C:/MT5/data')
        self._install(StrictMT5Mock(
            terminal=_Obj(path=str(terminal.parent), data_path=str(data)),
            account=_Obj(server='WMMarkets-Demo', trade_mode=1, login=1,
                         currency='USD', leverage=100, balance=1.0, equity=1.0)))
        with mock.patch.object(sr, 'terminal_running', return_value=True):
            with self.assertRaises(sr.GuardFailure) as ctx:
                sr.verify_running_demo(terminal, data)
        self.assertIn('NOT verified DEMO', str(ctx.exception))


if __name__ == '__main__':
    unittest.main()
