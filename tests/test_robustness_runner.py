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
        self.assertIn('not guarantees', text)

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
