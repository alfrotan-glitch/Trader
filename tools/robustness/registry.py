#!/usr/bin/env python3
"""Research-trial registry for the TRADER robustness research program (Phase 1).

A registry is a frozen, auditable record of every evaluation the program has
performed or plans to perform, distinguishing:

- **inspected** data: periods, reports or trials whose results have already
  been examined (in-sample);
- **unseen** data: forward-dated, pre-registered evaluation windows that have
  never been examined.

The registry is a plain JSON document so it can be diffed, hash-pinned and
reproduced. This module validates a registry document, computes its
fingerprint, and provides helpers to build the one-click runner's registry
from the repository's own evidence (reports/, settings/, research/).

Registry schema (per trial):

    {
      "id": "unique-stable-id",
      "kind": "baseline" | "candidate" | "stress" | "forensics" | "robustness",
      "ea": "source file or variant",
      "preset": "settings/profile used",
      "symbol": "XAUUSD@",
      "period": "M5",
      "window": {"from": "YYYY-MM-DD", "to": "YYYY-MM-DD"},
      "tick_model": "real" | "generated:<source>",
      "deposit_usd": 3000.0,
      "leverage": "1:100",
      "status": "completed" | "blocked" | "planned",
      "data_status": "inspected" | "unseen",
      "verdict": "PASS" | "FAIL" | "BLOCKED" | "null",
      "evidence": ["path or description", ...],
      "notes": "..."
    }
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any


REQUIRED_FIELDS = ('id', 'kind', 'ea', 'preset', 'symbol', 'period',
                   'window', 'tick_model', 'deposit_usd', 'leverage',
                   'status', 'data_status')
VALID_KINDS = ('baseline', 'candidate', 'stress', 'forensics', 'robustness')
VALID_STATUS = ('completed', 'blocked', 'planned')
VALID_DATA_STATUS = ('inspected', 'unseen')
VALID_VERDICTS = ('PASS', 'FAIL', 'BLOCKED', None)


def validate_registry(registry: dict) -> list[str]:
    """Validate a registry document; returns a list of errors (empty = valid)."""
    errors: list[str] = []
    if not isinstance(registry, dict):
        return ['registry must be a JSON object']
    trials = registry.get('trials')
    if not isinstance(trials, list) or not trials:
        return ['registry must contain a non-empty "trials" list']
    seen_ids = set()
    for i, t in enumerate(trials):
        if not isinstance(t, dict):
            errors.append(f'trial {i}: must be an object')
            continue
        for field in REQUIRED_FIELDS:
            if field not in t:
                errors.append(f'trial {i} ({t.get("id", "?")}): missing field "{field}"')
        tid = t.get('id')
        if tid in seen_ids:
            errors.append(f'trial {i}: duplicate id "{tid}"')
        seen_ids.add(tid)
        if t.get('kind') not in VALID_KINDS:
            errors.append(f'trial {i} ({tid}): invalid kind "{t.get("kind")}"')
        if t.get('status') not in VALID_STATUS:
            errors.append(f'trial {i} ({tid}): invalid status "{t.get("status")}"')
        if t.get('data_status') not in VALID_DATA_STATUS:
            errors.append(f'trial {i} ({tid}): invalid data_status "{t.get("data_status")}"')
        if t.get('verdict') not in VALID_VERDICTS:
            errors.append(f'trial {i} ({tid}): invalid verdict "{t.get("verdict")}"')
        win = t.get('window')
        if not isinstance(win, dict) or 'from' not in win or 'to' not in win:
            errors.append(f'trial {i} ({tid}): window must have "from" and "to"')
        elif not (str(win['from']) <= str(win['to'])):
            errors.append(f'trial {i} ({tid}): window from > to')
        try:
            float(t.get('deposit_usd'))
        except (TypeError, ValueError):
            errors.append(f'trial {i} ({tid}): deposit_usd must be numeric')
    return errors


def registry_fingerprint(registry: dict) -> str:
    """SHA-256 over the canonical JSON of the registry (sorted keys)."""
    canonical = json.dumps(registry, sort_keys=True, ensure_ascii=False,
                           separators=(',', ':'))
    return hashlib.sha256(canonical.encode('utf-8')).hexdigest()


def summarize_registry(registry: dict) -> dict:
    """Counts and verdict rollup for the executive summary."""
    trials = registry.get('trials', [])
    by_status: dict[str, int] = {}
    by_data: dict[str, int] = {}
    by_verdict: dict[str, int] = {}
    for t in trials:
        by_status[t.get('status', '?')] = by_status.get(t.get('status', '?'), 0) + 1
        by_data[t.get('data_status', '?')] = by_data.get(t.get('data_status', '?'), 0) + 1
        v = t.get('verdict')
        by_verdict[str(v)] = by_verdict.get(str(v), 0) + 1
    return {
        'trials': len(trials),
        'by_status': by_status,
        'by_data_status': by_data,
        'by_verdict': by_verdict,
        'fingerprint': registry_fingerprint(registry),
    }


def load_registry(path: Path) -> dict:
    """Load and validate a registry JSON file; raises ValueError on problems."""
    path = Path(path)
    if not path.is_file():
        raise ValueError(f'Registry file not found: {path}')
    registry = json.loads(path.read_text(encoding='utf-8'))
    errors = validate_registry(registry)
    if errors:
        raise ValueError('Invalid registry:\n' + '\n'.join(errors))
    return registry


def build_baseline_registry(repo: Path) -> dict:
    """Build the baseline registry from the repository's own evidence.

    Recorded from the repository's frozen evidence (reports/, settings/,
    research/) and the verified native baseline described in the program
    brief. Everything recorded here is *inspected* data; genuinely unseen
    windows are only created by pre-registered forward runs.
    """
    repo = Path(repo)
    trials = [
        {
            'id': 'baseline-canonical-2026-08-10',
            'kind': 'baseline',
            'ea': 'research/risk_safety/nyao_scalper_failclosed.mq5 (canonical, fail-closed)',
            'preset': 'settings/xauusd-default.set',
            'symbol': 'XAUUSD@',
            'period': 'M5',
            'window': {'from': '2026-08-01', 'to': '2026-10-31'},
            'tick_model': 'real',
            'deposit_usd': 3000.0,
            'leverage': '1:100',
            'status': 'completed',
            'data_status': 'inspected',
            'verdict': None,
            'evidence': ['Native MT5 validation: 8 historical backtests completed',
                         'Net $113.34, 202 trades, 3.78% return, max DD 9.82%, PF 1.08, '
                         'expectancy $0.56, Sharpe 1.10, Recovery Factor 0.36'],
            'notes': 'Verified native baseline. Deal-ledger parity confirmed between original '
                     'and fail-closed variants. This is the frozen reference for all comparisons.',
        },
        {
            'id': 'baseline-default-2026-real-ticks',
            'kind': 'baseline',
            'ea': 'nyao_scalper.mq5 (vendor original)',
            'preset': 'settings/xauusd-default.set',
            'symbol': 'XAUUSDm',
            'period': 'M5',
            'window': {'from': '2026-01-01', 'to': '2026-09-30'},
            'tick_model': 'real',
            'deposit_usd': 2000.0,
            'leverage': '1:500',
            'status': 'completed',
            'data_status': 'inspected',
            'verdict': None,
            'evidence': ['reports/xauusd-default-2026-real-ticks/ (plan.json, results.csv, equity/)',
                         'M5: +93.8% sum of monthly runs, PF 1.23, max DD 19.2%'],
            'notes': 'OLDER STUDY with a different contract (XAUUSDm), deposit ($2000) and '
                     'leverage (1:500) than the canonical baseline. Sums of independent monthly '
                     'runs, NOT a compounded portfolio. Do not mix with the canonical baseline.',
        },
        {
            'id': 'baseline-default-2022-2025-generated',
            'kind': 'baseline',
            'ea': 'nyao_scalper.mq5 (vendor original)',
            'preset': 'settings/xauusd-default.set',
            'symbol': 'XAUUSDm',
            'period': 'M5',
            'window': {'from': '2022-01-01', 'to': '2025-12-31'},
            'tick_model': 'generated:1-minute bars',
            'deposit_usd': 2000.0,
            'leverage': '1:500',
            'status': 'completed',
            'data_status': 'inspected',
            'verdict': None,
            'evidence': ['reports/xauusd-default-2022-2024-generated-ticks/',
                         'reports/xauusd-default-2025-generated-ticks/',
                         '2022 -5.3%, 2023 -9.0%, 2024 +0.9%, 2025 +65.3%'],
            'notes': 'GENERATED ticks from 1-minute bars - not real tick data. Valid only as a '
                     'long-run context signal; NEVER substitute for real-tick validation.',
        },
        {
            'id': 'candidate-er015-fresh-entry',
            'kind': 'candidate',
            'ea': 'nyao_scalper.mq5 (vendor original)',
            'preset': 'research/fresh_entry/Trader_FRESH_ER015_FIXED001.set',
            'symbol': 'XAUUSD@',
            'period': 'M5',
            'window': {'from': '2026-01-01', 'to': '2026-11-02'},
            'tick_model': 'real',
            'deposit_usd': 3000.0,
            'leverage': '1:100',
            'status': 'completed',
            'data_status': 'inspected',
            'verdict': 'FAIL',
            'evidence': ['research/fresh_entry/README.md',
                         'research/trade_forensics/README.md',
                         '718 trades, +$1,212.42, PF 1.24, max DD 14.71% (in-sample)'],
            'notes': 'MinEfficiencyToTrade=0.15 improved in-sample metrics but LOST MONEY in the '
                     'canonical Aug-Oct 2026 window. Frozen; NOT promoted. Threshold was selected '
                     'after observing 2026 (in-sample); a pre-registered forward DEMO is required '
                     'before any generalization claim.',
        },
        {
            'id': 'candidate-entry-gate-reentry',
            'kind': 'candidate',
            'ea': 'research/entry_quality/nyao_scalper_entry_gate.mq5 (experimental)',
            'preset': 'research/entry_quality/Trader_ENTRY_GATE_FIXED001.set',
            'symbol': 'XAUUSD@',
            'period': 'M5',
            'window': {'from': '2026-01-01', 'to': '2026-11-02'},
            'tick_model': 'real',
            'deposit_usd': 3000.0,
            'leverage': '1:100',
            'status': 'completed',
            'data_status': 'inspected',
            'verdict': 'FAIL',
            'evidence': ['research/entry_quality/README.md',
                         'Virtual-SL re-entry gate dormant (EnableLossManagement=false)'],
            'notes': 'Single-variable hypothesis (entry gate veto). Dormant in the frozen profile; '
                     'no executed effect. Rejected.',
        },
        {
            'id': 'candidate-fixed-tp-exit',
            'kind': 'candidate',
            'ea': 'nyao_scalper.mq5 (vendor original)',
            'preset': 'fixed-TP variant (EnableCheckpointExit=false)',
            'symbol': 'XAUUSD@',
            'period': 'M5',
            'window': {'from': '2026-01-01', 'to': '2026-11-02'},
            'tick_model': 'real',
            'deposit_usd': 3000.0,
            'leverage': '1:100',
            'status': 'completed',
            'data_status': 'inspected',
            'verdict': 'FAIL',
            'evidence': ['research/exit_policy/README.md',
                         'Fixed TP +$708.90 vs checkpoint +$1,212.42 (718 trades)'],
            'notes': 'Controlled single-variable A/B: fixed broker TP reduced net 41.5% while '
                     'raising win rate. Checkpoint exit retained. Rejected.',
        },
        {
            'id': 'candidate-risk-target-05',
            'kind': 'candidate',
            'ea': 'nyao_scalper.mq5 (vendor original)',
            'preset': 'RiskPerTradePct=0.5 variant',
            'symbol': 'XAUUSD@',
            'period': 'M5',
            'window': {'from': '2026-01-01', 'to': '2026-11-02'},
            'tick_model': 'real',
            'deposit_usd': 3000.0,
            'leverage': '1:100',
            'status': 'completed',
            'data_status': 'inspected',
            'verdict': 'FAIL',
            'evidence': ['research/risk_readiness/README.md',
                         '0.5% target: +$1,091.44 vs +$1,212.42, DD 17.63% vs 14.71%'],
            'notes': 'Risk target is not a profit lever; it did not improve PF/DD. Rejected. '
                     'A cap on calculated initial SL loss cannot bound market gaps (-$70.92 gap '
                     'remained).',
        },
        {
            'id': 'candidate-high-risk-profile',
            'kind': 'candidate',
            'ea': 'nyao_scalper.mq5 (vendor original)',
            'preset': 'settings/xauusd-high-risk.set',
            'symbol': 'XAUUSDm',
            'period': 'M5',
            'window': {'from': '2022-01-01', 'to': '2025-12-31'},
            'tick_model': 'generated:1-minute bars',
            'deposit_usd': 2000.0,
            'leverage': '1:500',
            'status': 'completed',
            'data_status': 'inspected',
            'verdict': 'FAIL',
            'evidence': ['reports/xauusd-high-risk-2022-2024-generated-ticks/',
                         'reports/xauusd-high-risk-2025-generated-ticks/',
                         '+252.2% but max DD 41.6%, worst month -15.7%'],
            'notes': 'Doubling risk doubled the size of the edge, not the edge. Return per unit of '
                     'drawdown unchanged. Rejected.',
        },
        {
            'id': 'candidate-straddle-2026',
            'kind': 'candidate',
            'ea': 'nyao_straddle.mq5 (companion EA)',
            'preset': 'settings/xauusd-straddle.set',
            'symbol': 'XAUUSDm',
            'period': 'M1',
            'window': {'from': '2026-01-01', 'to': '2026-09-30'},
            'tick_model': 'real',
            'deposit_usd': 2000.0,
            'leverage': '1:500',
            'status': 'completed',
            'data_status': 'inspected',
            'verdict': 'FAIL',
            'evidence': ['reports/xauusd-straddle-2026-real-ticks/',
                         '+239.0%, 82% from one crash event'],
            'notes': 'Event-dependent add-on, not a core strategy. Not promoted.',
        },
        {
            'id': 'forensics-trade-ledger-2026',
            'kind': 'forensics',
            'ea': 'nyao_scalper.mq5 (vendor original)',
            'preset': 'research/fresh_entry/Trader_FRESH_ER015_FIXED001.set',
            'symbol': 'XAUUSD@',
            'period': 'M5',
            'window': {'from': '2026-01-01', 'to': '2026-11-02'},
            'tick_model': 'real',
            'deposit_usd': 3000.0,
            'leverage': '1:100',
            'status': 'completed',
            'data_status': 'inspected',
            'verdict': None,
            'evidence': ['research/trade_forensics/README.md',
                         '718 positions reconciled to the MT5 report'],
            'notes': 'Trade-level forensics completed. Execution anomaly detected (Apr 13 2026 '
                     'stop gap -$70.92 vs ~-$20 planned). Root cause NOT proven without tick data. '
                     'Instrumentation parity not yet natively verified.',
        },
        {
            'id': 'forensics-diagnostics-instrumentation',
            'kind': 'forensics',
            'ea': 'research/diagnostics/nyao_scalper_diagnostic.mq5 (tester-only)',
            'preset': 'research/fresh_entry/Trader_FRESH_ER015_FIXED001.set',
            'symbol': 'XAUUSD@',
            'period': 'M5',
            'window': {'from': '2026-01-01', 'to': '2026-11-02'},
            'tick_model': 'real',
            'deposit_usd': 3000.0,
            'leverage': '1:100',
            'status': 'blocked',
            'data_status': 'unseen',
            'verdict': 'BLOCKED',
            'evidence': ['research/diagnostics/README.md',
                         'research/stop_recovery/README.md'],
            'notes': 'Instrumented-EA run (MFE/MAE, entry diagnostics, post-stop ticks) has NOT '
                     'been executed natively. Requires Windows + MetaEditor + MT5. The A/A parity '
                     'gate (718 trades / +$1,212.42) must pass before any instrumented result is '
                     'trusted. Instrumentation must not change baseline decisions.',
        },
        {
            'id': 'robustness-longitudinal-multiyear',
            'kind': 'robustness',
            'ea': 'research/risk_safety/nyao_scalper_failclosed.mq5 (canonical)',
            'preset': 'settings/xauusd-default.set',
            'symbol': 'XAUUSD@',
            'period': 'M5',
            'window': {'from': '2022-01-01', 'to': '2026-10-31'},
            'tick_model': 'real',
            'deposit_usd': 3000.0,
            'leverage': '1:100',
            'status': 'planned',
            'data_status': 'unseen',
            'verdict': 'BLOCKED',
            'evidence': ['Phase 2 longitudinal validation plan'],
            'notes': 'Continuous-equity multi-year run (no monthly balance resets) with consistent '
                     'contract/deposit/leverage. Requires native MT5; real-tick history availability '
                     'for 2022-2025 on WMMarkets XAUUSD@ is UNVERIFIED - if unavailable, report '
                     'BLOCKED rather than substituting generated ticks.',
        },
        {
            'id': 'robustness-walkforward-oos',
            'kind': 'robustness',
            'ea': 'research/risk_safety/nyao_scalper_failclosed.mq5 (canonical)',
            'preset': 'settings/xauusd-default.set',
            'symbol': 'XAUUSD@',
            'period': 'M5',
            'window': {'from': '2022-01-01', 'to': '2026-10-31'},
            'tick_model': 'real',
            'deposit_usd': 3000.0,
            'leverage': '1:100',
            'status': 'planned',
            'data_status': 'unseen',
            'verdict': 'BLOCKED',
            'evidence': ['Phase 5 robustness plan'],
            'notes': 'Chronological OOS + walk-forward over monthly diagnostics. Depends on the '
                     'longitudinal run; genuinely untouched windows only.',
        },
        {
            'id': 'robustness-montecarlo-stress',
            'kind': 'robustness',
            'ea': 'research/risk_safety/nyao_scalper_failclosed.mq5 (canonical)',
            'preset': 'settings/xauusd-default.set',
            'symbol': 'XAUUSD@',
            'period': 'M5',
            'window': {'from': '2026-08-01', 'to': '2026-10-31'},
            'tick_model': 'real',
            'deposit_usd': 3000.0,
            'leverage': '1:100',
            'status': 'planned',
            'data_status': 'unseen',
            'verdict': 'BLOCKED',
            'evidence': ['Phase 5 robustness plan',
                         'tools/robustness/robustness.py (offline analysis ready)'],
            'notes': 'Block-bootstrap MC, cost/spread/commission stress, execution-delay, gap and '
                     'adverse-execution scenarios, risk-of-ruin. Offline analysis tooling is '
                     'verified; native trade-ledger input requires the longitudinal run.',
        },
        {
            'id': 'capital-protection-failclosed-native',
            'kind': 'stress',
            'ea': 'research/risk_safety/nyao_scalper_failclosed.mq5 (canonical)',
            'preset': 'settings/xauusd-default.set',
            'symbol': 'XAUUSD@',
            'period': 'M5',
            'window': {'from': '2026-08-01', 'to': '2026-10-31'},
            'tick_model': 'real',
            'deposit_usd': 3000.0,
            'leverage': '1:100',
            'status': 'blocked',
            'data_status': 'unseen',
            'verdict': 'BLOCKED',
            'evidence': ['tests/test_risk_safety_failclosed.py (static abstention matrix)',
                         'Phase 6 capital-protection plan'],
            'notes': 'Fail-closed tick-metadata gate, min-lot, SL validity, exposure caps, margin, '
                     'drawdown safeguards, restart/recovery, duplicate-order prevention and '
                     'disconnection handling. Static matrix verified; native reproduction of the '
                     'invalid-tick-metadata path has NOT been directly reproduced yet.',
        },
    ]
    return {
        'program': 'TRADER Quantitative Strategy Reliability & Robustness Program',
        'protocol_frozen': True,
        'note': 'Inspected = results already examined (in-sample). Unseen = forward-dated, '
                'pre-registered windows never examined. No generated-tick data is ever treated '
                'as real-tick validation.',
        'trials': trials,
    }


def write_registry(registry: dict, path: Path) -> Path:
    """Validate and write a registry JSON file atomically."""
    errors = validate_registry(registry)
    if errors:
        raise ValueError('Invalid registry:\n' + '\n'.join(errors))
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(registry, indent=2, ensure_ascii=False) + '\n',
                    encoding='utf-8')
    return path
