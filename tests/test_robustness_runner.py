#!/usr/bin/env python3
"""Contract tests for the TRADER one-click robustness runner (RUN_ROBUSTNESS.bat).

Static source contract only - these do not run MetaTrader. They lock in the
one-click entry point, the reuse of the validated components, the safety
fences, the checkpoint/resume behavior, the no-fabrication rule and the
required evidence artifacts.
"""
from __future__ import annotations

import py_compile
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BAT = ROOT / 'RUN_ROBUSTNESS.bat'
RUNNER = ROOT / 'tools' / 'robustness' / 'runner.py'


class TestRobustnessRunnerOneClick(unittest.TestCase):
    def test_bat_is_the_single_one_click_entry_point(self):
        bat = BAT.read_text(encoding='utf-8')
        self.assertIn('py -3 "%~dp0tools\\robustness\\runner.py" %*', bat)
        self.assertIn('TRADER_ROBUSTNESS_RESULTS.zip', bat)
        self.assertIn('exit /b %EXITCODE%', bat)
        self.assertNotIn('pause', bat)
        # No live trading, no broker orders.
        self.assertNotIn('OrderSend', bat)

    def test_runner_syntax_compiles(self):
        py_compile.compile(str(RUNNER), doraise=True)

    def test_runner_reuses_validated_components(self):
        text = RUNNER.read_text(encoding='utf-8')
        # Reuses the validated guard/launch/verify/pack pattern.
        self.assertIn('import auto_nyao_stop_recovery as sr', text)
        # Reuses the validated tester engine and one-click runner pieces.
        self.assertIn('from backtest.nyao_backtest import', text)
        self.assertIn('from run_tester import', text)
        # Reuses the validated fail-closed installer.
        self.assertIn('run_risk_safety_installer', text)
        # Reuses the credential-safe ZIP packer.
        self.assertIn('pack_evidence', text)

    def test_runner_is_safety_fenced(self):
        text = RUNNER.read_text(encoding='utf-8')
        # Never sends broker orders, never enables live trading.
        self.assertNotIn('OrderSend', text)
        self.assertNotIn('EnableAlgoTrading', text)
        self.assertNotIn('ChartAttach', text)
        self.assertIn("'live_trading_permitted': False", text)
        # The canonical EA and presets are hash-pinned, never overwritten.
        self.assertIn('REQUIRED_ORIGINAL_SHA', text)
        self.assertIn('nyao_scalper.mq5', text)

    def test_runner_has_checkpoint_resume(self):
        text = RUNNER.read_text(encoding='utf-8')
        self.assertIn('checkpoint', text)
        self.assertIn('--resume', text)
        self.assertIn('checkpoint.json', text)

    def test_runner_phases_present(self):
        text = RUNNER.read_text(encoding='utf-8')
        for phase in ('phase_registry', 'phase_evidence_audit',
                      'phase_longitudinal', 'phase_forensics',
                      'phase_robustness', 'phase_capital_protection',
                      'phase_gates_and_pack'):
            self.assertIn(phase, text)

    def test_runner_gates_are_frozen_and_documented(self):
        text = RUNNER.read_text(encoding='utf-8')
        self.assertIn('oos_profit_factor_min', text)
        self.assertIn('max_equity_drawdown_pct_max', text)
        self.assertIn('sharpe_min', text)
        self.assertIn('recovery_factor_min', text)
        self.assertIn('NOT guarantees', text)

    def test_runner_never_fabricates_blocked_data(self):
        text = ' '.join(RUNNER.read_text(encoding='utf-8').split())
        # Native BLOCKED paths report the reason; no invented results.
        self.assertIn("'BLOCKED'", text)
        self.assertIn('BLOCKED (no MT5', text)
        self.assertIn('not fabricated', text)

    def test_runner_verdicts_are_pass_fail_blocked(self):
        text = RUNNER.read_text(encoding='utf-8')
        self.assertIn("'PASS'", text)
        self.assertIn("'FAIL'", text)
        self.assertIn("'BLOCKED'", text)

    def test_runner_uses_continuous_capital_protocol(self):
        # Correction 1: ONE uninterrupted pass; never stitched reset monthly runs.
        text = RUNNER.read_text(encoding='utf-8')
        self.assertIn('single uninterrupted', text)
        self.assertIn('continuous-capital protocol', text)
        self.assertIn('longitudinal_continuous', text)
        # No monthly-run stitching presented as continuous performance.
        self.assertNotIn('aggregate_equity_series(stitched', text)
        self.assertIn('period_statistics', text)

    def test_runner_gates_are_evidence_driven(self):
        # Correction 2: gates computed from this run's evidence, not hardcoded.
        text = RUNNER.read_text(encoding='utf-8')
        self.assertIn('candidate_approval', text)
        self.assertIn('baseline_assessment', text)
        self.assertIn('evidence_ref', text)
        # The hardcoded baseline dict must feed the baseline assessment only.
        self.assertIn('VERIFIED_BASELINE', text)
        self.assertIn('_baseline_assessment', text)

    def test_runner_uses_native_trade_ledger(self):
        # Correction 3: trade-level statistics from the native deal ledger.
        text = RUNNER.read_text(encoding='utf-8')
        self.assertIn('parse_native_deal_ledger', text)
        self.assertIn('trade_ledger', text)
        self.assertIn('chronological_trade_split', text)
        self.assertIn('cost_per_trade_usd', text)

    def test_runner_forensics_requires_aa_parity(self):
        # Correction 4: instrumented forensics only after verified A/A parity.
        text = RUNNER.read_text(encoding='utf-8')
        self.assertIn('compare_native_reports', text)
        self.assertIn('aa_parity', text)
        self.assertIn('DIAGNOSTIC_EXPERT', text)
        self.assertIn('_run_aa_parity', text)

    def test_runner_separates_statistical_from_native_tests(self):
        # Correction 5: approximate simulations vs genuine native execution tests.
        text = RUNNER.read_text(encoding='utf-8')
        self.assertIn('native_execution_tests', text)
        self.assertIn('execution_delay', text)
        self.assertIn('approximate', text)

    def test_runner_reuses_full_native_safety_workflow(self):
        # Correction 6: the complete validated RUN_TESTER native workflow.
        text = RUNNER.read_text(encoding='utf-8')
        for fn in ('verify_demo_after_autostart', 'resolve_xau_symbol',
                   'tester_history_probe', 'recheck_history_after_probe',
                   'close_terminal', 'run_risk_safety_installer',
                   '_install_diagnostics'):
            self.assertIn(fn, text, f'missing native workflow step {fn}')

    def test_runner_resume_and_atomic_pack(self):
        # Correction 7: validated checkpoints, output restoration, atomic ZIP.
        text = RUNNER.read_text(encoding='utf-8')
        self.assertIn('_validate_checkpoint', text)
        self.assertIn('_restore_outputs', text)
        self.assertIn('_atomic_pack', text)
        self.assertIn('--no-retry-blocked', text)
        self.assertIn('os.replace', text)
        self.assertIn('manifest.json', text)


class TestRobustnessPackageLayout(unittest.TestCase):
    def test_package_modules_exist(self):
        pkg = ROOT / 'tools' / 'robustness'
        for name in ('__init__.py', 'metrics.py', 'forensics.py',
                     'robustness.py', 'registry.py', 'evidence.py',
                     'runner.py'):
            self.assertTrue((pkg / name).is_file(), f'missing {name}')

    def test_modules_compile(self):
        pkg = ROOT / 'tools' / 'robustness'
        for p in pkg.glob('*.py'):
            py_compile.compile(str(p), doraise=True)

    def test_no_third_party_dependencies(self):
        # The robustness package must be pure stdlib (no numpy/pandas imports).
        pkg = ROOT / 'tools' / 'robustness'
        for p in pkg.glob('*.py'):
            text = p.read_text(encoding='utf-8')
            for banned in ('import numpy', 'import pandas', 'import scipy'):
                self.assertNotIn(banned, text, f'{p.name} imports {banned}')


if __name__ == '__main__':
    unittest.main()
