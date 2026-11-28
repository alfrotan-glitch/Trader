#!/usr/bin/env python3
"""Tests for the TRADER research-trial registry (Phase 1)."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_TOOLS = ROOT / 'tools'
if str(_TOOLS) not in sys.path:
    sys.path.insert(0, str(_TOOLS))

from robustness import registry  # noqa: E402


class TestRegistryValidation(unittest.TestCase):
    def _trial(self, **overrides):
        t = {
            'id': 't1', 'kind': 'baseline', 'ea': 'x.mq5', 'preset': 'y.set',
            'symbol': 'XAUUSD@', 'period': 'M5',
            'window': {'from': '2026-01-01', 'to': '2026-10-31'},
            'tick_model': 'real', 'deposit_usd': 3000.0, 'leverage': '1:100',
            'status': 'completed', 'data_status': 'inspected', 'verdict': None,
        }
        t.update(overrides)
        return t

    def test_valid_registry(self):
        reg = {'trials': [self._trial()]}
        self.assertEqual(registry.validate_registry(reg), [])

    def test_missing_field(self):
        t = self._trial()
        del t['symbol']
        errors = registry.validate_registry({'trials': [t]})
        self.assertTrue(any('symbol' in e for e in errors))

    def test_duplicate_id(self):
        reg = {'trials': [self._trial(), self._trial()]}
        errors = registry.validate_registry(reg)
        self.assertTrue(any('duplicate' in e for e in errors))

    def test_invalid_enums(self):
        reg = {'trials': [
            self._trial(kind='bogus'),
            self._trial(id='t2', status='weird'),
            self._trial(id='t3', data_status='maybe'),
            self._trial(id='t4', verdict='MAYBE'),
        ]}
        errors = registry.validate_registry(reg)
        self.assertTrue(any('invalid kind' in e for e in errors))
        self.assertTrue(any('invalid status' in e for e in errors))
        self.assertTrue(any('invalid data_status' in e for e in errors))
        self.assertTrue(any('invalid verdict' in e for e in errors))

    def test_window_order(self):
        reg = {'trials': [self._trial(window={'from': '2026-10-01', 'to': '2026-01-01'})]}
        errors = registry.validate_registry(reg)
        self.assertTrue(any('from > to' in e for e in errors))

    def test_empty_trials(self):
        self.assertTrue(registry.validate_registry({'trials': []}))


class TestRegistryFingerprint(unittest.TestCase):
    def test_fingerprint_stable_and_order_independent(self):
        reg = {'trials': [
            {'id': 'a', 'kind': 'baseline', 'ea': 'e', 'preset': 'p', 'symbol': 'S',
             'period': 'M5', 'window': {'from': '2026-01-01', 'to': '2026-02-01'},
             'tick_model': 'real', 'deposit_usd': 1.0, 'leverage': '1:100',
             'status': 'completed', 'data_status': 'inspected'},
            {'id': 'b', 'kind': 'baseline', 'ea': 'e', 'preset': 'p', 'symbol': 'S',
             'period': 'M5', 'window': {'from': '2026-01-01', 'to': '2026-02-01'},
             'tick_model': 'real', 'deposit_usd': 1.0, 'leverage': '1:100',
             'status': 'completed', 'data_status': 'inspected'},
        ]}
        fp1 = registry.registry_fingerprint(reg)
        fp2 = registry.registry_fingerprint(json.loads(json.dumps(reg)))
        self.assertEqual(fp1, fp2)
        self.assertEqual(len(fp1), 64)


class TestBaselineRegistry(unittest.TestCase):
    def test_build_and_validate(self):
        reg = registry.build_baseline_registry(ROOT)
        self.assertEqual(registry.validate_registry(reg), [])

    def test_canonical_baseline_present_and_frozen(self):
        reg = registry.build_baseline_registry(ROOT)
        by_id = {t['id']: t for t in reg['trials']}
        base = by_id['baseline-canonical-2026-08-10']
        self.assertEqual(base['symbol'], 'XAUUSD@')
        self.assertEqual(base['deposit_usd'], 3000.0)
        self.assertEqual(base['leverage'], '1:100')
        self.assertEqual(base['tick_model'], 'real')
        self.assertEqual(base['status'], 'completed')
        self.assertEqual(base['data_status'], 'inspected')

    def test_er015_not_promoted(self):
        reg = registry.build_baseline_registry(ROOT)
        er = next(t for t in reg['trials'] if t['id'] == 'candidate-er015-fresh-entry')
        self.assertEqual(er['verdict'], 'FAIL')
        self.assertEqual(er['data_status'], 'inspected')

    def test_generated_ticks_flagged(self):
        reg = registry.build_baseline_registry(ROOT)
        gen = next(t for t in reg['trials']
                   if t['id'] == 'baseline-default-2022-2025-generated')
        self.assertEqual(gen['tick_model'], 'generated:1-minute bars')

    def test_native_blocked_trials_are_unseen(self):
        reg = registry.build_baseline_registry(ROOT)
        for t in reg['trials']:
            if t['status'] in ('blocked', 'planned'):
                self.assertEqual(t['data_status'], 'unseen')
                self.assertEqual(t['verdict'], 'BLOCKED')

    def test_write_and_load_roundtrip(self):
        reg = registry.build_baseline_registry(ROOT)
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'registry.json'
            registry.write_registry(reg, p)
            loaded = registry.load_registry(p)
            self.assertEqual(registry.registry_fingerprint(loaded),
                             registry.registry_fingerprint(reg))

    def test_write_rejects_invalid(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'bad.json'
            with self.assertRaises(ValueError):
                registry.write_registry({'trials': []}, p)

    def test_summarize(self):
        reg = registry.build_baseline_registry(ROOT)
        s = registry.summarize_registry(reg)
        self.assertEqual(s['trials'], len(reg['trials']))
        self.assertIn('by_status', s)
        self.assertIn('by_verdict', s)


if __name__ == '__main__':
    unittest.main()
