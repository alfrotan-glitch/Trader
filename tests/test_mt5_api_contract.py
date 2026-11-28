#!/usr/bin/env python3
"""Functional contract tests for the MetaTrader5 API usage in the one-click path.

Uses a STRICT mock of the official MetaTrader5 package surface: any attribute
that is not part of the official API raises AttributeError - exactly like the
real package, which caused the native defect
(module 'MetaTrader5' has no attribute 'copy_rates').

The mock returns REAL NumPy structured arrays with the official MT5 rates
dtype (time, open, high, low, close, tick_volume, spread, real_volume) - the
same type the actual package returns - so that implicit boolean evaluation
(which raises "truth value of an array is ambiguous" on multi-row data) is
exercised exactly as it would be on the owner's machine.

Covers: explicit symbol selection (symbol_select), the recent-bar availability
probe (copy_rates_from_pos), calendar-aware coverage (weekends/holidays do not
false-fail; genuine missing session data does), None / empty / one-row /
multi-row arrays, chunked history requests, delayed synchronization, partial
history, post-probe synchronization, and the DEMO verification path.
"""
from __future__ import annotations

import datetime as dt
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

_TOOLS = Path(__file__).resolve().parents[1] / 'tools'
if str(_TOOLS) not in sys.path:
    sys.path.insert(0, str(_TOOLS))

import run_tester  # noqa: E402
import auto_nyao_stop_recovery as sr  # noqa: E402

# The official MetaTrader5 copy_rates_* return dtype (structured NumPy array
# with these named fields - confirmed against the official package).
MT5_RATES_DTYPE = np.dtype([
    ('time', 'i8'), ('open', 'f8'), ('high', 'f8'), ('low', 'f8'),
    ('close', 'f8'), ('tick_volume', 'i8'), ('spread', 'i8'),
    ('real_volume', 'i8'),
])


class _Obj:
    def __init__(self, **kw):
        self.__dict__.update(kw)


def _bars(n, start_ts):
    """A REAL NumPy structured array of n M5 bars, 300 s apart (official dtype)."""
    return np.array([(int(start_ts) + i * 300, 1.0, 2.0, 0.5, 1.5, 10, 0, 0)
                     for i in range(n)], dtype=MT5_RATES_DTYPE)


def _weekday_bars(start_day, days, bars_per_day=200):
    """NumPy structured bars for each non-weekend day in the range."""
    out = []
    day = start_day
    for _ in range(days):
        if day.weekday() < 5:
            ts = int(dt.datetime.combine(day, dt.time(),
                                         tzinfo=dt.timezone.utc).timestamp())
            out.append(_bars(bars_per_day, ts))
        day += dt.timedelta(days=1)
    return np.concatenate(out) if out else np.array([], dtype=MT5_RATES_DTYPE)


def _xau_info(digits=2, point='0.01', min_lot=0.01):
    return _Obj(digits=digits, point=point, min_lot=min_lot, volume_min=0.01,
                trade_stops_level=100, enabled=True, visible=True)


class StrictMT5Mock:
    """Only the official MetaTrader5 API surface used by the one-click path.

    Anything else raises AttributeError - mirroring the real package, which
    caused the native defect: module 'MetaTrader5' has no attribute 'copy_rates'.
    Rates are returned as real NumPy structured arrays (or None), like the
    actual package.
    """

    TIMEFRAME_M5 = 1

    def __init__(self, symbols=None, symbol_infos=None, history_queue=None,
                 history_default=None, probe_default=None,
                 symbol_select_result=True, account=None, terminal=None,
                 last_error=(0, 'No error')):
        self.symbols = symbols if symbols is not None else []
        self.symbol_infos = symbol_infos or {}
        self.history_queue = list(history_queue or [])
        self.history_default = history_default
        self.probe_default = (probe_default if probe_default is not None
                              else np.array([], dtype=MT5_RATES_DTYPE))
        self.symbol_select_result = symbol_select_result
        self.account = account or _Obj(server='WMMarkets-Demo', trade_mode=0,
                                       login=10001, currency='USD', leverage=100,
                                       balance=3000.0, equity=3000.0)
        self.terminal = terminal or _Obj(path='', data_path='', maxbars=5000)
        self.last_error_value = last_error
        self.initialize_calls = 0
        self.shutdown_calls = 0
        self.history_calls = []
        self.probe_calls = []
        self.select_calls = []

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

    def symbol_select(self, symbol, enable):
        self.select_calls.append({'symbol': symbol, 'enable': enable})
        return self.symbol_select_result

    def copy_rates_from_pos(self, symbol, timeframe, position, count):
        self.probe_calls.append({'symbol': symbol, 'timeframe': timeframe,
                                 'position': position, 'count': count})
        return self.probe_default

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

    def test_strict_mock_returns_official_numpy_dtype(self):
        mock = StrictMT5Mock(history_default=_bars(3, self._start_ts()))
        bars = mock.copy_rates_range('XAUUSD@', 1, dt.datetime.now(), dt.datetime.now())
        self.assertIsInstance(bars, np.ndarray)
        self.assertEqual(bars.dtype, MT5_RATES_DTYPE)
        # The real package's multi-row arrays must NOT be truth-evaluated.
        with self.assertRaises(ValueError):
            bool(bars)

    # ------------------------------------------------------------ happy path

    def test_resolve_selects_symbol_and_uses_copy_rates_range_with_utc(self):
        from_dt, to_dt = self._window()
        mt5_mock = self._install(StrictMT5Mock(
            symbols=[_Obj(name='XAUUSD@'), _Obj(name='XAUUSD')],
            symbol_infos={'XAUUSD@': _xau_info(), 'XAUUSD': _xau_info()},
            probe_default=_bars(3, dt.datetime(2026, 11, 27,
                                               tzinfo=dt.timezone.utc).timestamp()),
            history_default=_bars(500, int(self._start_ts()))))
        symbol, candidates, history, env, coverage = run_tester.resolve_xau_symbol(
            Path('terminal64.exe'), from_dt, to_dt)
        # The previously validated WMMarkets symbol is preferred.
        self.assertEqual(symbol, 'XAUUSD@')
        self.assertEqual(mt5_mock.select_calls[0]['symbol'], 'XAUUSD@')
        self.assertTrue(mt5_mock.select_calls[0]['enable'])
        # 500 returned bars, but only the 290 inside the one-day window count
        # toward coverage (the returned range is kept in the diagnostics).
        self.assertEqual(history, 290)
        self.assertTrue(coverage['ok'])
        self.assertEqual(len(mt5_mock.history_calls), 1)          # no copy_rates call
        call = mt5_mock.history_calls[0]
        self.assertEqual(call['symbol'], 'XAUUSD@')
        self.assertEqual(call['timeframe'], StrictMT5Mock.TIMEFRAME_M5)
        for arg in (call['from'], call['to']):                    # UTC-aware datetimes
            self.assertIsNotNone(arg.tzinfo)
            self.assertEqual(arg.utcoffset(), dt.timedelta(0))
        # The recent-bar availability probe uses the official from_pos API.
        self.assertEqual(mt5_mock.probe_calls[0]['symbol'], 'XAUUSD@')
        self.assertEqual(mt5_mock.probe_calls[0]['position'], 0)
        self.assertEqual(env['history_bars_m5'], 290)
        self.assertEqual(env['history_source'], 'chart_api')
        self.assertEqual(env['history_attempts'][0]['attempt'], 1)
        # The official return is (time, ...) rows: bar times must be read
        # by index (no .time attribute access on the real dtype).
        self.assertEqual(env['history_first_bar_utc'], '2026.08.01 00:00')
        self.assertEqual(env['history_last_bar_utc'], '2026.08.02 17:35')
        self.assertEqual(env['history_window_utc'], ['2026.08.01 00:00',
                                                     '2026.08.02 00:00'])

    def test_resolve_writes_diagnostics_before_any_guard(self):
        from_dt, to_dt = self._window()
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp)
            mt5_mock = self._install(StrictMT5Mock(
                symbols=[_Obj(name='XAUUSD@')],
                symbol_infos={'XAUUSD@': _xau_info()},
                history_default=_bars(500, int(self._start_ts()))))
            run_tester.resolve_xau_symbol(Path('terminal64.exe'), from_dt, to_dt, run_dir)
            diag = (run_dir / 'environment' / 'history_sync.json')
            self.assertTrue(diag.is_file())
            data = json.loads(diag.read_text(encoding='utf-8'))
            for key in ('selected_symbol', 'symbol_choice', 'candidates',
                        'contract_spec', 'account', 'terminal', 'probes',
                        'range_requests', 'attempts', 'coverage',
                        'requested_window_utc', 'returned_range_utc'):
                self.assertIn(key, data)
            self.assertEqual(data['selected_symbol'], 'XAUUSD@')
            self.assertEqual(data['terminal']['max_bars'], 5000)
            self.assertEqual(data['account']['server'], 'WMMarkets-Demo')

    # ------------------------------------------------------------ array shapes

    def test_resolve_handles_multirow_numpy_arrays(self):
        # The regression: multi-row NumPy structured arrays must be handled
        # with explicit None/length checks - never implicit boolean evaluation.
        from_dt, to_dt = self._window()
        self._install(StrictMT5Mock(
            symbols=[_Obj(name='XAUUSD@')],
            symbol_infos={'XAUUSD@': _xau_info()},
            history_default=_bars(400, int(self._start_ts()))))
        with mock.patch('time.sleep'):
            symbol, _, history, env, coverage = run_tester.resolve_xau_symbol(
                Path('terminal64.exe'), from_dt, to_dt)
        self.assertEqual(symbol, 'XAUUSD@')
        self.assertTrue(coverage['ok'])
        self.assertEqual(history, 290)

    def test_resolve_handles_one_row_numpy_array(self):
        from_dt, to_dt = self._window()
        self._install(StrictMT5Mock(
            symbols=[_Obj(name='XAUUSD@')],
            symbol_infos={'XAUUSD@': _xau_info()},
            history_default=_bars(1, int(self._start_ts()))))
        with mock.patch('time.sleep'):
            _, _, history, env, coverage = run_tester.resolve_xau_symbol(
                Path('terminal64.exe'), from_dt, to_dt)
        self.assertFalse(coverage['ok'])
        self.assertEqual(history, 1)

    def test_resolve_handles_empty_numpy_array(self):
        from_dt, to_dt = self._window()
        mt5_mock = self._install(StrictMT5Mock(
            symbols=[_Obj(name='XAUUSD@')],
            symbol_infos={'XAUUSD@': _xau_info()},
            history_default=np.array([], dtype=MT5_RATES_DTYPE)))
        with mock.patch('time.sleep'):
            _, _, history, env, coverage = run_tester.resolve_xau_symbol(
                Path('terminal64.exe'), from_dt, to_dt)
        self.assertFalse(coverage['ok'])
        self.assertEqual(history, 0)
        self.assertEqual(len(mt5_mock.history_calls), run_tester.HISTORY_MAX_ATTEMPTS)

    def test_resolve_handles_none_history(self):
        from_dt, to_dt = self._window()
        mt5_mock = self._install(StrictMT5Mock(
            symbols=[_Obj(name='XAUUSD@')],
            symbol_infos={'XAUUSD@': _xau_info()},
            history_default=None))
        with mock.patch('time.sleep'):
            _, _, history, env, coverage = run_tester.resolve_xau_symbol(
                Path('terminal64.exe'), from_dt, to_dt)
        self.assertFalse(coverage['ok'])
        self.assertEqual(history, 0)
        self.assertEqual(len(mt5_mock.history_calls), run_tester.HISTORY_MAX_ATTEMPTS)

    def test_chunked_history_merges_numpy_arrays(self):
        # The chunked strategy requests 30-day sub-ranges; each chunk returns
        # a NumPy structured array that must be merged without ambiguity errors.
        from_dt = dt.datetime(2026, 8, 1)
        to_dt = dt.datetime(2026, 11, 1)                    # ~3 months -> 4 chunks
        # Queue: attempt 1 empty; attempt 2 returns one bar per chunk.
        chunks = []
        start = int(dt.datetime(2026, 8, 1, tzinfo=dt.timezone.utc).timestamp())
        for i in range(4):
            chunks.append(_bars(1, start + i * 30 * 86400))
        mt5_mock = self._install(StrictMT5Mock(
            symbols=[_Obj(name='XAUUSD@')],
            symbol_infos={'XAUUSD@': _xau_info()},
            history_queue=[np.array([], dtype=MT5_RATES_DTYPE)] + chunks))
        with mock.patch('time.sleep'):
            _, _, history, env, coverage = run_tester.resolve_xau_symbol(
                Path('terminal64.exe'), from_dt, to_dt)
        # 4 chunks merged -> 4 bars, far below the minimum -> not covered,
        # but the merge itself must not raise and must record the chunks.
        self.assertFalse(coverage['ok'])
        self.assertEqual(history, 4)
        # 1 full-range attempt + 4 chunked sub-range requests + final full-range.
        self.assertEqual(len(mt5_mock.history_calls), 6)

    # ------------------------------------------------------------ failure paths

    def test_resolve_empty_history_with_last_error_success_is_reported(self):
        # The native failure mode: all attempts return zero bars while
        # last_error reports Success. Coverage must be reported as incomplete
        # (not fabricated), with the attempts and last_error in evidence.
        from_dt, to_dt = self._window()
        mt5_mock = self._install(StrictMT5Mock(
            symbols=[_Obj(name='XAUUSD@')],
            symbol_infos={'XAUUSD@': _xau_info()},
            history_default=np.array([], dtype=MT5_RATES_DTYPE),
            last_error=(1, 'Success')))
        with mock.patch('time.sleep'):
            symbol, _, history, env, coverage = run_tester.resolve_xau_symbol(
                Path('terminal64.exe'), from_dt, to_dt)
        self.assertFalse(coverage['ok'])
        self.assertEqual(history, 0)
        self.assertEqual(len(mt5_mock.history_calls), run_tester.HISTORY_MAX_ATTEMPTS)
        self.assertEqual(len(env['history_attempts']), run_tester.HISTORY_MAX_ATTEMPTS)
        for entry in env['history_attempts']:
            self.assertEqual(entry['bars'], 0)
            self.assertFalse(entry['coverage_ok'])

    def test_resolve_none_history_with_last_error(self):
        from_dt, to_dt = self._window()
        mt5_mock = self._install(StrictMT5Mock(
            symbols=[_Obj(name='XAUUSD@')],
            symbol_infos={'XAUUSD@': _xau_info()},
            history_default=None, last_error=(10004, 'history not enough')))
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch('time.sleep'):
                _, _, history, env, coverage = run_tester.resolve_xau_symbol(
                    Path('terminal64.exe'), from_dt, to_dt, Path(tmp))
            # The last_error evidence is preserved in the written diagnostics.
            diag = json.loads((Path(tmp) / 'environment' / 'history_sync.json')
                              .read_text(encoding='utf-8'))
        self.assertFalse(coverage['ok'])
        self.assertEqual(history, 0)
        self.assertEqual(len(mt5_mock.history_calls), run_tester.HISTORY_MAX_ATTEMPTS)
        self.assertEqual(diag['last_error'], [10004, 'history not enough'])

    def test_resolve_unselected_symbol_blocked(self):
        from_dt, to_dt = self._window()
        self._install(StrictMT5Mock(
            symbols=[_Obj(name='XAUUSD@')],
            symbol_infos={'XAUUSD@': _xau_info()},
            symbol_select_result=None))
        with self.assertRaises(sr.GuardFailure) as ctx:
            run_tester.resolve_xau_symbol(Path('terminal64.exe'), from_dt, to_dt)
        self.assertIn('symbol_select', str(ctx.exception))

    def test_resolve_handles_insufficient_history(self):
        from_dt, to_dt = self._window()
        self._install(StrictMT5Mock(
            symbols=[_Obj(name='XAUUSD@')],
            symbol_infos={'XAUUSD@': _xau_info()},
            history_default=_bars(50, int(self._start_ts()))))
        with mock.patch('time.sleep'):
            _, _, history, env, coverage = run_tester.resolve_xau_symbol(
                Path('terminal64.exe'), from_dt, to_dt)
        self.assertFalse(coverage['ok'])
        self.assertEqual(history, 50)

    def test_resolve_retries_bounded_then_succeeds(self):
        from_dt, to_dt = self._window()
        mt5_mock = self._install(StrictMT5Mock(
            symbols=[_Obj(name='XAUUSD@')],
            symbol_infos={'XAUUSD@': _xau_info()},
            history_queue=[None, None, _bars(400, int(self._start_ts()))]))
        with mock.patch('time.sleep'):
            symbol, _, history, env, coverage = run_tester.resolve_xau_symbol(
                Path('terminal64.exe'), from_dt, to_dt)
        self.assertEqual(symbol, 'XAUUSD@')
        self.assertTrue(coverage['ok'])
        self.assertEqual(history, 290)
        self.assertEqual(len(mt5_mock.history_calls), 3)
        self.assertEqual(len(env['history_attempts']), 3)
        self.assertEqual(env['history_attempts'][0]['bars'], 0)
        self.assertEqual(env['history_attempts'][2]['bars'], 290)

    def test_resolve_ambiguous_specs_blocked(self):
        from_dt, to_dt = self._window()
        self._install(StrictMT5Mock(
            symbols=[_Obj(name='XAUUSD'), _Obj(name='XAUUSD@')],
            symbol_infos={'XAUUSD': _xau_info(digits=2),
                          'XAUUSD@': _xau_info(digits=3)}))
        with self.assertRaises(sr.GuardFailure) as ctx:
            run_tester.resolve_xau_symbol(Path('terminal64.exe'), from_dt, to_dt)
        self.assertIn('AMBIGUOUS XAUUSD SPECS', str(ctx.exception))

    def test_resolve_no_xau_candidates_blocked(self):
        from_dt, to_dt = self._window()
        self._install(StrictMT5Mock(symbols=[_Obj(name='EURUSD')]))
        with self.assertRaises(sr.GuardFailure) as ctx:
            run_tester.resolve_xau_symbol(Path('terminal64.exe'), from_dt, to_dt)
        self.assertIn('not available', str(ctx.exception))

    def test_resolve_no_symbols_blocked(self):
        from_dt, to_dt = self._window()
        self._install(StrictMT5Mock(symbols=[]))
        with self.assertRaises(sr.GuardFailure) as ctx:
            run_tester.resolve_xau_symbol(Path('terminal64.exe'), from_dt, to_dt)
        self.assertIn('no symbols', str(ctx.exception))

    # ------------------------------------------------------------ calendar-aware coverage

    def test_coverage_accepts_weekend_window_boundaries(self):
        # The requested window begins on Saturday and ends on Sunday: normal
        # weekends must NOT cause a false failure.
        start = dt.datetime(2026, 8, 1, tzinfo=dt.timezone.utc)   # Saturday
        self.assertEqual(start.weekday(), 5)
        from_dt, to_dt = start, start + dt.timedelta(days=8)      # next Sunday
        bars = _weekday_bars(start.date(), 8)
        holidays = run_tester._trading_holidays(2026, 2026)
        report = run_tester.coverage_report(bars, from_dt.timestamp(),
                                            to_dt.timestamp(), holidays)
        self.assertTrue(report['ok'])
        self.assertEqual(report['missing_days'], [])
        self.assertEqual(report['missing_gaps'], [])
        self.assertGreaterEqual(report['bar_count'], run_tester.MIN_HISTORY_BARS)

    def test_coverage_detects_partial_history(self):
        # Only part of the window's trading days have data -> genuine failure.
        start = dt.datetime(2026, 8, 3, tzinfo=dt.timezone.utc)   # Monday
        from_dt, to_dt = start, start + dt.timedelta(days=3)      # Mon-Wed
        bars = np.concatenate([
            _bars(200, int(from_dt.timestamp())),
            _bars(200, int(from_dt.timestamp()) + 86400)])
        holidays = run_tester._trading_holidays(2026, 2026)
        report = run_tester.coverage_report(bars, from_dt.timestamp(),
                                            to_dt.timestamp(), holidays)
        self.assertFalse(report['ok'])
        self.assertIn('2026.08.05', report['missing_days'])

    def test_coverage_detects_genuine_missing_session_gap(self):
        # Every weekday has bars, but a >12 h hole inside a trading day is
        # genuine missing trading-session data.
        start = dt.datetime(2026, 8, 3, tzinfo=dt.timezone.utc)   # Monday
        from_dt, to_dt = start, start + dt.timedelta(days=5)      # Mon-Fri
        bars = _weekday_bars(start.date(), 5)
        # Punch a Wednesday hole: keep only 00:00-01:00 and 23:00-23:55.
        wed = int(dt.datetime(2026, 8, 5, tzinfo=dt.timezone.utc).timestamp())
        kept = bars[(bars['time'] <= wed + 3600) | (bars['time'] >= wed + 23 * 3600)]
        holidays = run_tester._trading_holidays(2026, 2026)
        report = run_tester.coverage_report(kept, from_dt.timestamp(),
                                            to_dt.timestamp(), holidays)
        self.assertFalse(report['ok'])
        self.assertEqual(report['missing_days'], [])               # days present
        self.assertNotEqual(report['missing_gaps'], [])            # but gap detected

    def test_coverage_accepts_friday_evening_weekend_closure(self):
        # A broker that closes each day at 16:35 UTC produces a Friday-evening
        # + weekend gap (~31 h). The trading-time run inside it (7 h) is under
        # the intraday tolerance, so this must NOT be a false failure.
        start = dt.datetime(2026, 8, 3, tzinfo=dt.timezone.utc)   # Monday
        from_dt, to_dt = start, start + dt.timedelta(days=8)      # Mon-Fri + weekend
        bars = _weekday_bars(start.date(), 8, bars_per_day=200)    # 00:00-16:35
        holidays = run_tester._trading_holidays(2026, 2026)
        report = run_tester.coverage_report(bars, from_dt.timestamp(),
                                            to_dt.timestamp(), holidays)
        self.assertTrue(report['ok'])
        self.assertEqual(report['missing_gaps'], [])

    def test_coverage_rejects_bars_outside_the_window(self):
        start = dt.datetime(2026, 8, 3, tzinfo=dt.timezone.utc)   # Monday
        from_dt, to_dt = start, start + dt.timedelta(days=5)
        # Bars from the FOLLOWING week: nothing inside the requested window.
        bars = _weekday_bars(start.date() + dt.timedelta(days=7), 5)
        holidays = run_tester._trading_holidays(2026, 2026)
        report = run_tester.coverage_report(bars, from_dt.timestamp(),
                                            to_dt.timestamp(), holidays)
        self.assertFalse(report['ok'])
        self.assertEqual(report['bar_count'], 0)

    def test_coverage_holidays_do_not_false_fail(self):
        # A week containing a common holiday: the holiday weekday may have no
        # bars without failing coverage.
        start = dt.datetime(2026, 12, 21, tzinfo=dt.timezone.utc)  # Monday
        from_dt, to_dt = start, start + dt.timedelta(days=5)      # Mon-Fri
        bars = _weekday_bars(start.date(), 5)
        holidays = run_tester._trading_holidays(2026, 2026)
        # Dec 25 (in the holiday set) with no bars must NOT be flagged.
        fri = int(dt.datetime(2026, 12, 25, tzinfo=dt.timezone.utc).timestamp())
        kept2 = bars[bars['time'] < fri]
        report2 = run_tester.coverage_report(kept2, from_dt.timestamp(),
                                             to_dt.timestamp(), holidays)
        self.assertNotIn('2026.12.25', report2['missing_days'])

    def test_delayed_synchronization_succeeds_after_polling(self):
        # The terminal has no data yet (empty probe + empty first range), then
        # the background synchronization completes and the range request
        # returns full coverage.
        from_dt, to_dt = self._window()
        mt5_mock = self._install(StrictMT5Mock(
            symbols=[_Obj(name='XAUUSD@')],
            symbol_infos={'XAUUSD@': _xau_info()},
            probe_default=np.array([], dtype=MT5_RATES_DTYPE),
            history_queue=[np.array([], dtype=MT5_RATES_DTYPE),
                           _bars(400, int(self._start_ts()))]))
        with mock.patch('time.sleep'):
            _, _, history, env, coverage = run_tester.resolve_xau_symbol(
                Path('terminal64.exe'), from_dt, to_dt)
        self.assertTrue(coverage['ok'])
        self.assertEqual(history, 290)
        self.assertEqual(len(mt5_mock.history_calls), 2)           # full + chunked
        self.assertEqual(env['history_attempts'][0]['bars'], 0)
        self.assertEqual(env['history_attempts'][1]['bars'], 290)

    # ------------------------------------------------------------ post-probe path

    def test_recheck_after_probe_preserves_original_diagnostics(self):
        # The post-probe re-check must write its own diagnostics file and must
        # NOT overwrite the original chart-API history_sync.json.
        from_dt, to_dt = self._window()
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp)
            (run_dir / 'environment').mkdir(parents=True, exist_ok=True)
            (run_dir / 'environment' / 'history_sync.json').write_text(
                json.dumps({'selected_symbol': 'XAUUSD@', 'original': True}),
                encoding='utf-8')
            mt5_mock = self._install(StrictMT5Mock(
                symbols=[_Obj(name='XAUUSD@')],
                symbol_infos={'XAUUSD@': _xau_info()},
                history_default=_bars(400, int(self._start_ts()))))
            with mock.patch('time.sleep'):
                coverage, env = run_tester.recheck_history_after_probe(
                    Path('terminal64.exe'), 'XAUUSD@', from_dt, to_dt, run_dir)
            original = json.loads((run_dir / 'environment' / 'history_sync.json')
                                  .read_text(encoding='utf-8'))
            recheck = json.loads((run_dir / 'environment'
                                  / run_tester.SYNC_RECHECK_DIAG_NAME)
                                 .read_text(encoding='utf-8'))
        self.assertTrue(coverage['ok'])
        self.assertEqual(env['history_source'], 'tester_probe')
        self.assertTrue(original['original'])                        # preserved
        self.assertTrue(recheck['recheck_after_probe'])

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
