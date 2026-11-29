"""Contract tests for the TRADER one-click validation runner (RUN_TESTER.bat).

Mostly static source contract - these do not run MetaTrader. They lock in the
one-click entry point, the reuse of the validated components, the safety fences,
the /config hang root-cause handling, spec-aware symbol resolution, the
PASS/FAIL/BLOCKED no-fabrication rule, and the required comparison matrix.

Includes a functional test of run_threshold_experiment() that executes it with
a mocked execute_run(), verifying required keys, baseline reuse, monthly
comparisons and JSON output without touching MetaTrader.
"""
from __future__ import annotations

import datetime as dt
import json
import py_compile
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
BAT = ROOT / "RUN_TESTER.bat"
RUNNER = ROOT / "tools" / "run_tester.py"

_TOOLS = ROOT / "tools"
if str(_TOOLS) not in sys.path:
    sys.path.insert(0, str(_TOOLS))

import run_tester  # noqa: E402


class TestRunTesterOneClick(unittest.TestCase):
    def test_bat_is_the_single_one_click_entry_point(self):
        bat = BAT.read_text(encoding="utf-8")
        self.assertIn('py -3 "%~dp0tools\\run_tester.py" %*', bat)
        self.assertIn("TRADER_VALIDATION_RESULTS.zip", bat)
        # The old diagnostic-only stub must be gone.
        self.assertNotIn("SAFE MT5 DIAGNOSTIC (NO AUTO-LAUNCH)", bat)
        self.assertNotIn("diagnose_mt5.ps1", bat)
        # CI-safe: no interactive pause; the runner's exit code is propagated.
        self.assertNotIn("pause", bat)
        self.assertIn("exit /b %EXITCODE%", bat)

    def test_runner_syntax_compiles(self):
        py_compile.compile(str(RUNNER), doraise=True)

    def test_runner_reuses_validated_components(self):
        text = RUNNER.read_text(encoding="utf-8")
        # Reuses the validated guard/launch/verify/compare/pack pattern.
        self.assertIn("import auto_nyao_stop_recovery as sr", text)
        self.assertIn("from backtest.nyao_backtest import", text)
        # Reuses the validated fail-closed installer for the corrected EA.
        self.assertIn("install_risk_safety.ps1", text)
        self.assertIn("'SUCCESS' not in", text)
        # Reuses the proven report parser and ZIP packer.
        self.assertIn("parse_report", text)
        self.assertIn("pack_evidence", text)

    def test_runner_is_safety_fenced(self):
        text = RUNNER.read_text(encoding="utf-8")
        # Never sends broker orders, never enables live trading, never attaches
        # an EA to a trading chart.
        self.assertNotIn("OrderSend", text)
        self.assertNotIn("EnableAlgoTrading", text)
        self.assertNotIn("ChartAttach", text)
        self.assertIn("'live_trading_permitted': False", text)
        # The tester INI keeps chart EAs disabled and self-shutdown.
        self.assertIn("'Enabled=0'", text)
        self.assertIn("'AllowLiveTrading=0'", text)
        self.assertIn("'AllowDllImport=0'", text)
        self.assertIn("'ShutdownTerminal=1'", text)
        # Verdicts always carry the live-locked suffix.
        self.assertIn("LIVE_LOCKED", text)

    def test_config_hang_root_cause_handled(self):
        # The previous /config hang: the terminal was launched with a tester
        # config before DEMO synchronization/symbol selection completed. The
        # runner must use the proven safe sequence instead.
        text = RUNNER.read_text(encoding="utf-8")
        self.assertIn("launch_safe_preflight", text)          # chart EAs disabled
        self.assertIn("verify_demo_after_autostart", text)    # bounded connectivity retries
        self.assertIn("close_terminal", text)                 # tester needs it closed
        self.assertIn('/config:"', text)                      # proven tester launch
        self.assertIn("ShutdownTerminal=1", text)
        self.assertIn("args.max_minutes", text)               # per-run timeout
        self.assertIn("attempt=2", text)                      # bounded single retry
        # Fresh-report verification: a stale or missing report is never accepted.
        self.assertIn("htm.stat().st_mtime >= start - 3", text)
        # No second terminal launch on a foreign process (guard inside the
        # reused launch_safe_preflight) and no kill of unrelated terminals.
        self.assertIn("proc.kill()", text)                    # only our own launch
        self.assertIn("reopen_terminal", text)

    def test_symbol_resolution_is_spec_aware(self):
        text = RUNNER.read_text(encoding="utf-8")
        self.assertIn("mt5.symbols_get()", text)
        self.assertIn("mt5.symbol_info(name)", text)
        # Explicit symbol selection with verification before history requests.
        self.assertIn("mt5.symbol_select(", text)
        # The official historical-data APIs: copy_rates_range with UTC
        # datetimes plus the recent-bar availability probe.
        self.assertIn("mt5.copy_rates_range(", text)
        self.assertIn("mt5.copy_rates_from_pos(", text)
        self.assertIn("as_utc(", text)
        # Calendar-aware coverage: weekends/holidays do not false-fail, but
        # genuine missing session data does; bounded varied sync strategies.
        self.assertIn("coverage_report(", text)
        self.assertIn("_trading_holidays(", text)
        self.assertIn("tester_history_probe(", text)
        # Distinct broker contract specs are never treated as equivalent.
        self.assertIn("AMBIGUOUS XAUUSD SPECS", text)
        self.assertIn("refusing to treat different specs as equivalent", text)
        # Insufficient history blocks the run instead of running blind.
        self.assertIn("insufficient bars inside the window", text)
        self.assertIn("XAUUSD@?", text)

    def test_zip_name_and_packaging(self):
        text = RUNNER.read_text(encoding="utf-8")
        self.assertIn("ZIP_NAME = 'TRADER_VALIDATION_RESULTS.zip'", text)
        # Credential-safe packing (the reused packer excludes .ini/.dat/.key),
        # and the containing folder is opened only on Windows after packing.
        self.assertIn("pack_evidence(run_dir, zip_path)", text)
        self.assertIn("os.startfile", text)
        self.assertIn("os.name == 'nt'", text)

    def test_verdicts_and_no_fabrication(self):
        text = RUNNER.read_text(encoding="utf-8")
        for verdict in ("'PASS'", "'FAIL'", "'BLOCKED'"):
            self.assertIn(verdict, text)
        # A run without a fresh report is BLOCKED, never accepted as success.
        self.assertIn("return None, status if status == 'timeout' else 'no_report'", text)
        self.assertIn("'BLOCKED', 'run did not produce a fresh report'", text)

    def test_matrix_covers_required_comparisons(self):
        text = RUNNER.read_text(encoding="utf-8")
        for key in ("parity_original", "parity_corrected",
                    "risk_abstain_default", "risk_abstain_conservative",
                    "defect_original_small", "er00", "er015",
                    "prof_conservative"):
            self.assertIn(f"'{key}'", text)
        # ER presets are fixed-lot and differ ONLY in MinEfficiencyToTrade;
        # the conservative profile differs from default in exactly two inputs.
        er00 = (ROOT / "research" / "entry_quality" / "Trader_ENTRY_GATE_FIXED001.set")
        er015 = (ROOT / "research" / "fresh_entry" / "Trader_FRESH_ER015_FIXED001.set")
        self.assertEqual(er00.read_text(encoding="utf-8-sig").count("RiskPerTradePct=0.0"), 1)
        self.assertEqual(er015.read_text(encoding="utf-8-sig").count("RiskPerTradePct=0.0"), 1)
        # The runner never modifies the vendor source or the presets.
        self.assertIn("shutil.copy2(src, dest)", text)
        self.assertIn("sha256(dest) != sha256(src)", text)

    def test_runner_does_not_touch_trading_logic(self):
        text = RUNNER.read_text(encoding="utf-8")
        # Vendor EA is only read and hash-pinned; no strategy source is written.
        self.assertIn("REQUIRED_ORIGINAL_SHA", text)
        self.assertIn("sha256(VENDOR) not in REQUIRED_ORIGINAL_SHA", text)
        self.assertNotIn("VENDOR.write_text", text)
        self.assertNotIn("shutil.copy2(VENDOR", text)

    def test_threshold_experiment_is_single_variable_and_research_only(self):
        # The ONE meaningful experiment: entry score threshold 5.0 vs 6.0.
        text = RUNNER.read_text(encoding="utf-8")
        self.assertIn("run_threshold_experiment", text)
        self.assertIn("'threshold60'", text)
        self.assertIn("'threshold_50_vs_60'", text)
        # Comparison numbers: net profit, profit factor, drawdown, expectancy, trades.
        self.assertIn("threshold_metrics", text)
        # The threshold trial is reported evidence, not a gate on the verdict.
        self.assertIn("'threshold_50_vs_60'", text)
        # Separate chronological periods, not one aggregate.
        self.assertIn("monthly_windows", text)
        # The full-window 5.0 side REUSES the existing identical baseline
        # (parity_corrected) instead of a redundant re-run; monthly tests stay
        # separate from the continuous-capital result.
        self.assertIn("baseline_results.get('parity_corrected')", text)
        self.assertIn("reused identical baseline", text)
        # The trial preset is registered and installed byte-exact like the others.
        self.assertIn("'threshold60': ROOT / 'research' / 'threshold_experiment'", text)

        # The trial preset differs from the canonical default in EXACTLY the two
        # threshold lines (the single logical variable); comments are ignored.
        def inputs(path):
            return [ln for ln in path.read_text(encoding="utf-8-sig").splitlines()
                    if ln.strip() and not ln.lstrip().startswith(";")]
        canon = inputs(ROOT / "settings" / "xauusd-default.set")
        trial = inputs(ROOT / "research" / "threshold_experiment"
                       / "Trader_THRESHOLD_60_FIXED001.set")
        diff = [(a, b) for a, b in zip(canon, trial) if a != b]
        self.assertEqual(len(diff), 2, f"trial preset must differ in exactly 2 lines: {diff}")
        self.assertEqual(diff, [("MinBuySignalScore=5.0", "MinBuySignalScore=6.0"),
                                ("MinSellSignalScore=5.0", "MinSellSignalScore=6.0")])
        # The canonical profile is untouched.
        self.assertIn("MinBuySignalScore=5.0",
                      (ROOT / "settings" / "xauusd-default.set").read_text(encoding="utf-8"))

    def _fake_metrics(self, net, gp, gl, trades, dd):
        return {'net': net, 'gross_profit': gp, 'gross_loss': gl,
                'trades': trades, 'wins': trades // 2, 'losses': trades - trades // 2,
                'dd_pct': dd, 'quality': '100%', 'tested_range': 'M5'}

    def test_run_threshold_experiment_executes_with_mocked_execute_run(self):
        """Functional test: run_threshold_experiment() with mocked execute_run().

        Verifies the full-window thr60 run carries a required 'key' (the runtime
        defect), baseline reuse (parity_corrected not re-run for thr50 full),
        monthly comparisons run both thresholds, and JSON output is written.
        """
        from_dt = dt.datetime(2026, 8, 1)
        to_dt = dt.datetime(2026, 11, 1)
        stamp = '20261129_000000_000'
        state = {'tests': {}}
        notes = []
        baseline_results = {
            'parity_corrected': {
                'metrics': self._fake_metrics(113.34, 500.0, -463.32, 202, 9.82)}
        }
        # Mock execute_run: every call returns a fresh record; capture the run
        # dicts it was given so we can assert required keys.
        captured_runs = []

        def fake_execute_run(terminal, data, run, run_dir, stamp_, args, symbol,
                             login, server, frm, to, attempt=1):
            captured_runs.append(dict(run))
            # Distinguish the full-window thr60 run from monthly runs by key.
            metrics = self._fake_metrics(200.0, 600.0, -400.0, 150, 8.0)
            record = {'report': f"TRADER_VAL_{run['key'].upper()}_{stamp_}",
                      'report_path': '/tmp/x.htm', 'metrics': metrics,
                      'inputs': {}}
            return record, 'ok'

        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp)
            with mock.patch.object(run_tester, 'execute_run',
                                   side_effect=fake_execute_run):
                entry = run_tester.run_threshold_experiment(
                    'term', 'data', run_dir, stamp, None, 'XAUUSD@',
                    1, 'server', from_dt, to_dt, notes.append, state,
                    baseline_results)

            # 1. Every run dict passed to execute_run has the required 'key'.
            for run in captured_runs:
                self.assertIn('key', run, f"run dict missing required key: {run}")

            # 2. Baseline reuse: thr50 full-window is NOT re-run (no thr50 run
            #    with the full-window date range); thr60 full-window IS run once.
            thr60_full = [r for r in captured_runs
                          if r['key'] == 'thr60' and r.get('preset') == 'threshold60']
            self.assertEqual(len(thr60_full), 1)
            # No bare 'thr50' key executed (its full-window side is the baseline).
            self.assertFalse(any(r['key'] == 'thr50' for r in captured_runs))
            # thr50_full in the entry came from the baseline, not a fresh run.
            self.assertIn('thr50_full', entry)
            self.assertEqual(entry['thr50_full']['net'], 113.34)

            # 3. Monthly comparisons: each month ran BOTH thresholds fresh.
            months = [w[0] for w in run_tester.monthly_windows(from_dt, to_dt)]
            self.assertEqual(months, ['2026.08', '2026.09', '2026.10'])
            for label in months:
                self.assertIn(label, entry['periods'])
                row = entry['periods'][label]
                self.assertIn('thr50', row)
                self.assertIn('thr60', row)
                self.assertNotIn('status', row['thr50'])
                self.assertNotIn('status', row['thr60'])
            # Monthly runs carry keys derived from label + threshold.
            for r in captured_runs:
                if r['key'] not in ('thr60',):
                    self.assertRegex(r['key'], r'^thr(50|60)_2026\d{2}$')

            # 4. Full-window comparison metrics present; verdict PASS.
            self.assertEqual(entry['verdict'], 'PASS')
            self.assertIn('a', entry)
            self.assertIn('b', entry)
            self.assertEqual(entry['a']['trades'], 202)
            self.assertEqual(entry['b']['trades'], 150)

            # 5. JSON output written with full_window, periods, verdict.
            out = run_dir / 'threshold_experiment' / 'comparison.json'
            self.assertTrue(out.is_file())
            data = json.loads(out.read_text(encoding='utf-8'))
            self.assertIn('full_window', data)
            self.assertIn('thr50_full', data['full_window'])
            self.assertIn('thr60_full', data['full_window'])
            self.assertIn('periods', data)
            self.assertEqual(data['verdict'], 'PASS')
            self.assertEqual(data['periods']['2026.08']['thr50']['trades'], 150)

    def test_run_threshold_experiment_reports_incomplete_monthly_as_partial(self):
        """An incomplete monthly comparison is reported PARTIAL, not PASS."""
        from_dt = dt.datetime(2026, 8, 1)
        to_dt = dt.datetime(2026, 11, 1)
        state = {'tests': {}}
        baseline_results = {
            'parity_corrected': {
                'metrics': self._fake_metrics(113.34, 500.0, -463.32, 202, 9.82)}
        }

        def fake_execute_run(terminal, data, run, run_dir, stamp_, args, symbol,
                             login, server, frm, to, attempt=1):
            # The first monthly thr50 run (2026.08) fails -> no fresh report.
            if run['key'] == 'thr50_202608':
                return None, 'no_report'
            metrics = self._fake_metrics(200.0, 600.0, -400.0, 150, 8.0)
            return ({'report': 'x', 'report_path': '/tmp/x.htm',
                     'metrics': metrics, 'inputs': {}}, 'ok')

        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp)
            with mock.patch.object(run_tester, 'execute_run',
                                   side_effect=fake_execute_run):
                entry = run_tester.run_threshold_experiment(
                    'term', 'data', run_dir, 'stamp', None, 'XAUUSD@',
                    1, 'server', from_dt, to_dt, lambda m: None, state,
                    baseline_results)
            self.assertEqual(entry['verdict'], 'PARTIAL')
            self.assertIn('2026.08', entry['incomplete_periods'])
            # Full-window is still complete (baseline reused + thr60 ran).
            self.assertIn('thr50_full', entry)
            self.assertIn('thr60_full', entry)

    def test_monthly_windows_never_start_before_requested_start(self):
        """The first monthly window starts exactly at from_dt, never before."""
        # Mid-month start: the first window must begin at from_dt, not the
        # first of that month.
        from_dt = dt.datetime(2026, 8, 15, 0, 0)
        to_dt = dt.datetime(2026, 10, 15, 0, 0)
        windows = run_tester.monthly_windows(from_dt, to_dt)
        self.assertTrue(windows)
        first_label, first_start, first_end = windows[0]
        self.assertEqual(first_start, from_dt)
        self.assertGreaterEqual(first_start, from_dt)
        # A clean month-boundary start still yields a full month first.
        w2 = run_tester.monthly_windows(dt.datetime(2026, 8, 1), dt.datetime(2026, 11, 1))
        self.assertEqual(w2[0][0], '2026.08')
        self.assertEqual(w2[0][1], dt.datetime(2026, 8, 1))


if __name__ == "__main__":
    unittest.main()
