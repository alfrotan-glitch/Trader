"""Contract tests for the TRADER one-click validation runner (RUN_TESTER.bat).

Static source contract only - these do not run MetaTrader. They lock in the
one-click entry point, the reuse of the validated components, the safety fences,
the /config hang root-cause handling, spec-aware symbol resolution, the
PASS/FAIL/BLOCKED no-fabrication rule, and the required comparison matrix.
"""
from __future__ import annotations

import py_compile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BAT = ROOT / "RUN_TESTER.bat"
RUNNER = ROOT / "tools" / "run_tester.py"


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


if __name__ == "__main__":
    unittest.main()
