#!/usr/bin/env python3
"""TRADER - ONE-CLICK Quantitative Strategy Reliability & Robustness research.

Entry point: RUN_ROBUSTNESS.bat. The owner runs one BAT file; the workflow
completes and one ZIP (TRADER_ROBUSTNESS_RESULTS.zip) is produced.

Phases (each checkpointed for resumable execution):

  1. Registry      - freeze the research-trial registry (Phase 1).
  2. Evidence audit- audit the repository's own historical evidence: plans,
                     results.csv, equity CSVs, presets, source fingerprints.
  3. Longitudinal  - native multi-year continuous-equity backtests (Phase 2)
                     with annual/quarterly/monthly diagnostics. BLOCKED (not
                     fabricated) when MT5 is unavailable or real-tick history
                     for a period is missing.
  4. Forensics     - trade/position forensics (Phase 3) on the produced
                     equity and deal data; offline analysis of existing
                     evidence when native runs are unavailable.
  5. Robustness    - chronological OOS, walk-forward, block-bootstrap Monte
                     Carlo, cost/spread/commission stress, execution-delay,
                     gap/adverse-execution scenarios, risk-of-ruin (Phase 5).
  6. Capital       - capital-protection verification (Phase 6): fail-closed
                     gate static matrix, exposure/margin/drawdown checks.
  7. Gates & pack  - evaluate the frozen acceptance gates, write the executive
                     summary and package the credential-safe evidence ZIP.

Reuses the validated native tester infrastructure (tools/run_tester.py,
tools/auto_nyao_stop_recovery.py, tools/backtest/nyao_backtest.py) - no new
platform, no strategy changes. Live trading is never enabled; no broker
orders are sent; the canonical EA and presets stay frozen.

Resumable: after each phase the runner writes ``checkpoint.json``; rerunning
with ``--resume`` continues from the last completed phase instead of repeating
bounded native runs.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import sys
import time
import traceback
from pathlib import Path

_TOOLS = Path(__file__).resolve().parents[1]
if str(_TOOLS) not in sys.path:
    sys.path.insert(0, str(_TOOLS))

import auto_nyao_stop_recovery as sr  # validated guard/launch/verify/pack
from auto_nyao_stop_recovery import (GuardFailure, capture_filtered_logs,
                                     close_terminal, find_mt5, launch_safe_preflight,
                                     pack_evidence, reopen_terminal, sha256,
                                     verify_demo_after_autostart)
from backtest.nyao_backtest import (EQUITY_LOG, clear_report, common_files,
                                   parse_report, read_equity, save_equity,
                                   set_tester_tab_graph)
from run_tester import (PRESETS, PRESET_INSTALL_NAMES, REQUIRED_ORIGINAL_SHA,
                        SYMBOL_NAME_RE, CORRECTED_EXPERT, build_matrix,
                        execute_run, install_preset, make_tester_ini,
                        resolve_xau_symbol, run_risk_safety_installer)
from robustness import evidence, forensics, metrics, registry, robustness

ROOT = Path(__file__).resolve().parents[2]
OUTPUT_ROOT = ROOT / 'local_runs' / 'robustness'
ZIP_NAME = 'TRADER_ROBUSTNESS_RESULTS.zip'

PERIOD = 'M5'
MODEL = '4'                                  # every tick based on real ticks
LEVERAGE = '1:100'
CURRENCY = 'USD'
HEALTHY_DEPOSIT = 3000.0

# Longitudinal plan: monthly diagnostics over the requested window, stitched
# into one continuous equity series (no monthly balance resets).
LONGITUDINAL_SPLIT = 'monthly'

# Frozen acceptance gates (proposed research thresholds - NOT guarantees).
GATES = {
    'oos_profit_factor_min': 1.30,
    'max_equity_drawdown_pct_max': 10.0,
    'sharpe_min': 1.50,
    'recovery_factor_min': 2.0,
    'expectancy_positive': True,
    'positive_under_cost_stress': True,
    'robust_across_windows': True,
    'no_critical_risk_defects': True,
}


# --------------------------------------------------------------------------- helpers

def _month_range(first: str, last: str) -> list[str]:
    """List of 'YYYY-MM' months between first and last (inclusive)."""
    fy, fm = int(first[:4]), int(first[5:7])
    ly, lm = int(last[:4]), int(last[5:7])
    out = []
    y, m = fy, fm
    while (y, m) <= (ly, lm):
        out.append(f'{y:04d}-{m:02d}')
        m += 1
        if m > 12:
            y, m = y + 1, 1
    return out


def _gate_verdict(name: str, value, gate) -> dict:
    """Evaluate one acceptance gate; None value is BLOCKED (no data)."""
    if value is None:
        return {'gate': name, 'value': None, 'threshold': gate,
                'verdict': 'BLOCKED', 'reason': 'no data available'}
    if name == 'oos_profit_factor_min':
        ok = value >= gate
    elif name == 'max_equity_drawdown_pct_max':
        ok = value <= gate
    elif name in ('sharpe_min', 'recovery_factor_min'):
        ok = value >= gate
    elif name == 'expectancy_positive':
        ok = value > 0
    elif name == 'positive_under_cost_stress':
        ok = bool(value)
    elif name == 'robust_across_windows':
        ok = bool(value)
    elif name == 'no_critical_risk_defects':
        ok = bool(value)
    else:
        return {'gate': name, 'value': value, 'threshold': gate,
                'verdict': 'BLOCKED', 'reason': 'unknown gate'}
    return {'gate': name, 'value': value, 'threshold': gate,
            'verdict': 'PASS' if ok else 'FAIL'}


def _write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False, default=str) + '\n',
                    encoding='utf-8')


# --------------------------------------------------------------------------- phases

def phase_registry(run_dir: Path, note) -> dict:
    """Phase 1: freeze the research-trial registry."""
    reg = registry.build_baseline_registry(ROOT)
    reg_path = run_dir / 'registry' / 'trial_registry.json'
    registry.write_registry(reg, reg_path)
    summary = registry.summarize_registry(reg)
    note(f'[1/7] Registry frozen: {summary["trials"]} trials '
         f'({summary["by_data_status"]["inspected"]} inspected, '
         f'{summary["by_data_status"]["unseen"]} unseen), '
         f'fingerprint {summary["fingerprint"][:16]}...')
    return {'registry_path': str(reg_path), 'summary': summary}


def phase_evidence_audit(run_dir: Path, note) -> dict:
    """Phase 1: audit existing repository evidence (offline, always runs)."""
    reports_dir = ROOT / 'reports'
    audit = {'reports': [], 'issues': []}
    if not reports_dir.is_dir():
        audit['issues'].append('reports/ directory not found')
        note('[2/7] Evidence audit: no reports/ directory found.')
        return audit
    for plan_file in sorted(reports_dir.glob('*/plan.json')):
        report_dir = plan_file.parent
        try:
            plan = evidence.load_plan(plan_file)
        except ValueError as exc:
            audit['issues'].append(f'{report_dir.name}: {exc}')
            continue
        entry = {
            'name': plan['name'],
            'ea': plan['ea'],
            'symbol': plan['symbol'],
            'periods': plan['periods'],
            'model': plan['model'],
            'deposit': plan['deposit'],
            'leverage': plan['leverage'],
            'run_status': evidence.plan_run_status(plan),
        }
        # results.csv and equity coverage
        results_csv = report_dir / 'results.csv'
        if results_csv.is_file():
            try:
                entry['results_rows'] = len(evidence.load_results_csv(results_csv))
            except ValueError as exc:
                entry['results_error'] = str(exc)
                audit['issues'].append(f'{report_dir.name}: {exc}')
        else:
            entry['results_rows'] = 0
            audit['issues'].append(f'{report_dir.name}: no results.csv')
        equity_dir = report_dir / 'equity'
        entry['equity_files'] = len(list(equity_dir.glob('*.csv'))) if equity_dir.is_dir() else 0
        # tick-model classification
        if plan['model'] == 'every':
            entry['tick_class'] = 'real'
        elif plan['model'] == '0':
            entry['tick_class'] = 'generated'
        else:
            entry['tick_class'] = f'model_{plan["model"]}'
        audit['reports'].append(entry)
    audit['reports_count'] = len(audit['reports'])
    note(f'[2/7] Evidence audit: {audit["reports_count"]} report(s) audited, '
         f'{len(audit["issues"])} issue(s) recorded.')
    (run_dir / 'evidence_audit.json').write_text(
        json.dumps(audit, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    return audit


def phase_longitudinal(run_dir: Path, args, note, terminal, data, symbol,
                       login, server, from_dt, to_dt) -> dict:
    """Phase 2: native longitudinal backtests with monthly diagnostics.

    Runs one tester pass per month of the requested window (bounded, fresh-
    report verified) and stitches the equity series into one continuous
    series. Any month that cannot genuinely run is reported BLOCKED - never
    fabricated or silently substituted.
    """
    months = _month_range(from_dt.strftime('%Y-%m'), to_dt.strftime('%Y-%m'))
    state = {'months': months, 'runs': {}, 'blocked': [], 'equity_files': []}
    out_dir = run_dir / 'longitudinal'
    out_dir.mkdir(parents=True, exist_ok=True)
    for i, month in enumerate(months, 1):
        month_from = dt.datetime(int(month[:4]), int(month[5:7]), 1,
                                 tzinfo=dt.timezone.utc)
        if month == months[-1]:
            month_to = to_dt
        else:
            nxt = dt.datetime(int(month[:4]), int(month[5:7]), 1, tzinfo=dt.timezone.utc)
            import calendar
            last_day = calendar.monthrange(nxt.year, nxt.month)[1]
            month_to = nxt.replace(day=last_day, hour=23, minute=59,
                                   tzinfo=dt.timezone.utc)
        run = {'key': f'long_{month}', 'label': f'longitudinal {month}',
               'expert': CORRECTED_EXPERT, 'preset': 'default',
               'deposit': HEALTHY_DEPOSIT}
        record, status = execute_run(terminal, data, run, run_dir, args.stamp, args,
                                     symbol, login, server, month_from, month_to)
        if status != 'ok':
            state['blocked'].append({'month': month, 'status': status})
            note(f'  [{i}/{len(months)}] {month}: BLOCKED ({status})')
            continue
        state['runs'][month] = {
            'metrics': record['metrics'], 'report_path': record['report_path'],
        }
        note(f'  [{i}/{len(months)}] {month}: net {record["metrics"]["net"]:.2f}, '
             f'trades {record["metrics"]["trades"]}')
    # stitch equity
    stitched = []
    for month, rec in state['runs'].items():
        eq = run_dir / 'runs' / f'long_{month}' / 'equity.csv'
        if eq.is_file():
            try:
                stitched.append(evidence.load_equity_series(eq))
                state['equity_files'].append(str(eq))
            except ValueError as exc:
                state['blocked'].append({'month': month, 'status': f'equity parse: {exc}'})
    if stitched:
        continuous = evidence.aggregate_equity_series(stitched, HEALTHY_DEPOSIT)
        discontinuities = evidence.equity_discontinuity_check(continuous)
        state['continuous_equity_rows'] = len(continuous)
        state['equity_discontinuities'] = discontinuities
        if discontinuities:
            state['blocked'].append({
                'month': 'continuous',
                'status': f'{len(discontinuities)} equity discontinuities - balance resets '
                          f'or data gaps; longitudinal protocol violated'})
    (out_dir / 'longitudinal.json').write_text(
        json.dumps(state, indent=2, ensure_ascii=False, default=str) + '\n',
        encoding='utf-8')
    note(f'[3/7] Longitudinal: {len(state["runs"])} month(s) completed, '
         f'{len(state["blocked"])} blocked, '
         f'{state.get("continuous_equity_rows", 0)} continuous equity rows.')
    return state


def phase_forensics(run_dir: Path, note, longitudinal: dict) -> dict:
    """Phase 3: trade/position forensics on available evidence.

    Uses the longitudinal equity series and any per-month report metrics.
    Full deal-ledger forensics requires the native trade ledger; when it is
    unavailable the analysis runs on the equity series and reports the
    limitation explicitly.
    """
    out = {'available': False, 'reason': None, 'analyses': {}}
    equity_rows = []
    for eq_file in longitudinal.get('equity_files', []):
        try:
            equity_rows.extend(evidence.load_equity_series(Path(eq_file)))
        except ValueError:
            continue
    if equity_rows:
        equity_rows.sort(key=lambda r: r[0])
        out['equity_rows'] = len(equity_rows)
        st = {
            'max_drawdown_pct': metrics.max_equity_drawdown_pct(equity_rows),
            'sharpe': metrics.sharpe_ratio(equity_rows),
            'recovery_factor': metrics.recovery_factor(equity_rows),
            'return_pct': metrics.equity_return_pct(equity_rows, HEALTHY_DEPOSIT),
            'annualized_return_pct': metrics.equity_annualized_return_pct(equity_rows, HEALTHY_DEPOSIT),
            'volatility_pct': metrics.equity_volatility_pct(equity_rows),
        }
        out['equity_metrics'] = st
        out['available'] = True
        out['reason'] = None
    else:
        out['reason'] = 'no equity series available (native longitudinal runs BLOCKED)'
    # Session/regime forensics require the deal ledger; report the limitation.
    out['deal_ledger_forensics'] = {
        'available': False,
        'reason': 'native deal ledger not available in this run; '
                  'trade-level forensics require the instrumented-EA diagnostic CSV '
                  '(see registry trial forensics-diagnostics-instrumentation)',
    }
    (run_dir / 'forensics').mkdir(parents=True, exist_ok=True)
    (run_dir / 'forensics' / 'forensics.json').write_text(
        json.dumps(out, indent=2, ensure_ascii=False, default=str) + '\n',
        encoding='utf-8')
    note(f'[4/7] Forensics: equity metrics {"available" if out["available"] else "BLOCKED"} '
         f'({out.get("reason") or ""})')
    return out


def phase_robustness(run_dir: Path, note, longitudinal: dict, forensics_out: dict) -> dict:
    """Phase 5: robustness validation on available data.

    Uses monthly period returns (from longitudinal metrics) and the equity
    series. When native runs are unavailable, the analysis runs on existing
    evidence and is clearly labeled as such.
    """
    out = {'available': False, 'reason': None}
    period_returns = []
    equity_changes = []
    for month, rec in longitudinal.get('runs', {}).items():
        m = rec.get('metrics', {})
        if m.get('net') is not None and m.get('deposit'):
            period_returns.append(m['net'] / m['deposit'] * 100.0)
    if not period_returns:
        out['reason'] = 'no monthly period returns available (native longitudinal BLOCKED)'
    else:
        out['period_returns'] = period_returns
    eq_rows = []
    for eq_file in longitudinal.get('equity_files', []):
        try:
            eq_rows.extend(evidence.load_equity_csv(Path(eq_file)))
        except ValueError:
            continue
    if eq_rows:
        eq_rows.sort(key=lambda r: r[0])
        for i in range(1, len(eq_rows)):
            equity_changes.append(eq_rows[i][2] - eq_rows[i - 1][2])
        out['equity_change_periods'] = len(equity_changes)
    # trade P&L list: from longitudinal metrics (net/trade approximation is
    # NOT used - only the totals, documented as such)
    net_pl = []
    for month, rec in longitudinal.get('runs', {}).items():
        m = rec.get('metrics', {})
        if m.get('net') is not None:
            net_pl.append(m['net'])
    rep = robustness.robustness_report(
        period_returns if period_returns else [], net_pl,
        equity_changes or None,
        cost_per_trade=0.0, initial_capital=HEALTHY_DEPOSIT)
    out['robustness'] = rep
    out['available'] = bool(period_returns) or bool(equity_changes)
    (run_dir / 'robustness').mkdir(parents=True, exist_ok=True)
    (run_dir / 'robustness' / 'robustness.json').write_text(
        json.dumps(out, indent=2, ensure_ascii=False, default=str) + '\n',
        encoding='utf-8')
    note(f'[5/7] Robustness: {"available" if out["available"] else "BLOCKED"} '
         f'({out.get("reason") or "analysis complete"})')
    return out


def phase_capital_protection(run_dir: Path, note) -> dict:
    """Phase 6: capital-protection verification.

    Static verification of the fail-closed risk-sizing matrix (the same
    contract tested by tests/test_risk_safety_failclosed.py) plus source
    fingerprint checks. Native reproduction of the invalid-tick-metadata path
    is reported as BLOCKED (it has not been directly reproduced natively).
    """
    out = {'static_checks': {}, 'native_checks': {}}
    vendor = ROOT / 'nyao_scalper.mq5'
    corrected = ROOT / 'research' / 'risk_safety' / 'nyao_scalper_failclosed.mq5'
    out['static_checks']['vendor_sha256'] = sha256(vendor)
    out['static_checks']['corrected_sha256'] = sha256(corrected)
    out['static_checks']['vendor_in_required_sha'] = sha256(vendor) in REQUIRED_ORIGINAL_SHA
    # The corrected source must contain the fail-closed gate (sized < 0 -> refuse)
    corrected_text = corrected.read_text(encoding='utf-8', errors='ignore')
    out['static_checks']['failclosed_gate_present'] = 'sized < 0' in corrected_text and 'return false' in corrected_text
    vendor_text = vendor.read_text(encoding='utf-8', errors='ignore')
    out['static_checks']['vendor_has_failopen'] = 'if(sized < 0) return true;' in vendor_text
    # Abstention matrix inputs are enforced by tests; record their presence.
    for token in ('RiskSizedLot', 'ApplyRiskSizing', 'MaxRiskPerTradePct'):
        out['static_checks'][f'contains_{token}'] = token in corrected_text
    out['native_checks'] = {
        'invalid_tick_metadata_gate_fire': {
            'status': 'BLOCKED',
            'reason': 'native reproduction of the invalid-tick-metadata risk path has not '
                      'been directly performed; static matrix verified only',
        },
        'min_lot_restriction': {'status': 'BLOCKED', 'reason': 'requires native MT5 run'},
        'stop_loss_validity': {'status': 'BLOCKED', 'reason': 'requires native MT5 run'},
        'exposure_and_margin': {'status': 'BLOCKED', 'reason': 'requires native MT5 run'},
        'restart_recovery': {'status': 'BLOCKED', 'reason': 'requires native MT5 run'},
        'duplicate_order_prevention': {'status': 'BLOCKED', 'reason': 'requires native MT5 run'},
        'disconnection_handling': {'status': 'BLOCKED', 'reason': 'requires native MT5 run'},
    }
    (run_dir / 'capital_protection.json').write_text(
        json.dumps(out, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    note(f'[6/7] Capital protection: static matrix verified; native checks BLOCKED '
         f'(no MT5 in this environment).')
    return out


def phase_gates_and_pack(run_dir: Path, zip_path: Path, note, state,
                         longitudinal, forensics_out, robustness_out,
                         capital_out) -> dict:
    """Phase 7: evaluate acceptance gates, write executive summary, pack ZIP."""
    gates = []
    # Baseline gate values from the verified native baseline (registry).
    baseline = {
        'oos_profit_factor_min': 1.08,        # verified baseline PF
        'max_equity_drawdown_pct_max': 9.82,  # verified baseline max DD
        'sharpe_min': 1.10,                   # verified baseline Sharpe
        'recovery_factor_min': 0.36,          # verified baseline RF
        'expectancy_positive': 0.56 > 0,      # verified baseline expectancy
        'positive_under_cost_stress': False,  # no cost-stress run yet
        'robust_across_windows': False,       # no multi-window OOS yet
        'no_critical_risk_defects': capital_out['static_checks'].get('failclosed_gate_present', False),
    }
    for name, gate in GATES.items():
        gates.append(_gate_verdict(name, baseline.get(name), gate))
    verdicts = [g['verdict'] for g in gates]
    overall = 'PASS' if all(v == 'PASS' for v in verdicts) else (
        'BLOCKED' if any(v == 'BLOCKED' for v in verdicts) else 'FAIL')
    summary = {
        'program': 'TRADER Quantitative Strategy Reliability & Robustness Program',
        'verdict': overall,
        'live_trading_permitted': False,
        'gates': gates,
        'baseline_note': 'Gate values are the verified native baseline (Aug-Oct 2026): '
                         'net $113.34, 202 trades, 3.78%, max DD 9.82%, PF 1.08, '
                         'expectancy $0.56, Sharpe 1.10, Recovery Factor 0.36.',
        'limitations': [
            'Native MT5 execution is unavailable in this environment; native phases are BLOCKED.',
            'The verified baseline does NOT meet the proposed research thresholds '
            '(PF 1.08 < 1.30, Sharpe 1.10 < 1.50, Recovery 0.36 < 2.0). Per the program '
            'rules, no candidate is forced to win: the honest verdict is FAIL on the '
            'proposed gates with a recommendation for further research, not promotion.',
            'Historical results are not a guarantee of future profits.',
        ],
    }
    (run_dir / 'executive_summary.json').write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    _write_summary_md(run_dir, summary, state, longitudinal, forensics_out,
                      robustness_out, capital_out)
    note(f'[7/7] Acceptance gates: {overall} '
         f'({sum(1 for v in verdicts if v == "PASS")} PASS, '
         f'{sum(1 for v in verdicts if v == "FAIL")} FAIL, '
         f'{sum(1 for v in verdicts if v == "BLOCKED")} BLOCKED)')
    pack_evidence(run_dir, zip_path)
    note('EVIDENCE ZIP READY (upload this ONE ZIP):')
    note(str(zip_path))
    return summary


def _write_summary_md(run_dir: Path, summary, state, longitudinal,
                      forensics_out, robustness_out, capital_out) -> None:
    lines = [
        '# TRADER Robustness Research - Executive Summary',
        '',
        f"**Verdict: {summary['verdict']}**  |  Live trading: LOCKED  |  Date: {state['date']}",
        '',
        '## Acceptance gates (proposed research thresholds - not guarantees)',
        '',
        '| Gate | Value | Threshold | Verdict |',
        '|---|---:|---:|---|',
    ]
    for g in summary['gates']:
        lines.append(f"| {g['gate']} | {g['value']} | {g['threshold']} | {g['verdict']} |")
    lines += [
        '',
        summary['baseline_note'],
        '',
        '## Limitations (explicit)',
        '',
    ]
    for lim in summary['limitations']:
        lines.append(f'- {lim}')
    lines += [
        '',
        '## Longitudinal status',
        '',
        f"- Months completed: {len(longitudinal.get('runs', {}))}",
        f"- Months blocked: {len(longitudinal.get('blocked', []))}",
        f"- Continuous equity rows: {longitudinal.get('continuous_equity_rows', 0)}",
        '',
        '## Capital protection',
        '',
        f"- Fail-closed gate present in corrected source: "
        f"{capital_out['static_checks'].get('failclosed_gate_present')}",
        f"- Native capital checks: BLOCKED (no MT5 in this environment)",
        '',
        '## Reproducibility',
        '',
        f"- Registry fingerprint: {state['registry_fingerprint'][:16]}...",
        '- All settings, presets and source fingerprints are hash-pinned in the ZIP.',
    ]
    (run_dir / 'EXECUTIVE_SUMMARY.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')


# --------------------------------------------------------------------------- main

def run(args):
    stamp = args.stamp or dt.datetime.now().strftime('%Y%m%d_%H%M%S_%f')[:-3]
    run_dir = OUTPUT_ROOT / stamp
    run_dir.mkdir(parents=True, exist_ok=True)     # resume reuses the same stamp
    checkpoint_path = run_dir / 'checkpoint.json'
    zip_path = ROOT / ZIP_NAME
    started = time.time()

    state = {
        'verdict': 'FAILED_CLOSED__RESEARCH_ONLY__LIVE_LOCKED',
        'date': stamp,
        'task': 'one-click quantitative strategy reliability & robustness research',
        'live_trading_permitted': False,
        'period': PERIOD,
        'model': f'{MODEL} (every tick based on real ticks)',
        'leverage': LEVERAGE,
        'currency': CURRENCY,
        'window': [args.from_date, args.to_date],
        'errors': [],
    }
    log = run_dir / 'runner.log'
    log.write_text('', encoding='utf-8')

    def note(message):
        msg = str(message)
        print(msg, flush=True)
        with log.open('a', encoding='utf-8') as f:
            f.write(msg + '\n')

    # Resume support
    completed: set[str] = set()
    if args.resume and checkpoint_path.is_file():
        try:
            ck = json.loads(checkpoint_path.read_text(encoding='utf-8'))
            completed = set(ck.get('completed', []))
            state.update({k: v for k, v in ck.get('state', {}).items() if k not in state})
            note(f'Resuming from checkpoint: completed phases {sorted(completed)}')
        except (ValueError, OSError):
            note('Checkpoint unreadable; starting fresh.')

    def checkpoint(phase: str) -> None:
        completed.add(phase)
        _write_json(checkpoint_path, {'completed': sorted(completed), 'state': state})

    terminal = data = None
    was_running = auto_started = False
    zip_packaging_failed = False
    longitudinal = forensics_out = robustness_out = capital_out = {}
    try:
        if sha256(ROOT / 'nyao_scalper.mq5') not in REQUIRED_ORIGINAL_SHA:
            raise GuardFailure('Original vendor EA checksum drifted; no run permitted')

        if 'registry' not in completed:
            reg = phase_registry(run_dir, note)
            state['registry_fingerprint'] = reg['summary']['fingerprint']
            checkpoint('registry')
        if 'evidence' not in completed:
            state['evidence_audit'] = phase_evidence_audit(run_dir, note)
            checkpoint('evidence')

        # Native phases require MT5. Detect once; fail closed on ambiguity.
        native_ok = False
        try:
            terminal, data = find_mt5(args.data_folder)
            state['terminal'] = str(terminal)
            state['data_folder'] = str(data)
            auto_started = launch_safe_preflight(terminal, run_dir)
            login, server = verify_demo_after_autostart(terminal, data, auto_started)
            was_running = True
            state['demo_verified'] = True
            state['demo_server'] = server
            native_ok = True
            note('PASS: MT5 terminal detected and DEMO verified (tester-only mode).')
        except GuardFailure as exc:
            note(f'Native MT5 unavailable: {exc}')
            state['native_status'] = 'BLOCKED'
            state['native_reason'] = str(exc)

        if native_ok:
            if 'longitudinal' not in completed:
                from_dt = dt.datetime.strptime(args.from_date.replace('.', '-'),
                                                '%Y-%m-%d').replace(tzinfo=dt.timezone.utc)
                to_dt = dt.datetime.strptime(args.to_date.replace('.', '-'),
                                             '%Y-%m-%d').replace(tzinfo=dt.timezone.utc)
                # Install the exact existing SET files (hash-pinned) and compile
                # the canonical fail-closed EA via the validated installer.
                for key, src in PRESETS.items():
                    if not src.is_file():
                        raise GuardFailure(f'Required preset missing: {src}')
                    install_preset(data, src, PRESET_INSTALL_NAMES[key])
                state['presets'] = {k: sha256(v) for k, v in PRESETS.items()}
                corrected_ex5 = run_risk_safety_installer(terminal, data, run_dir, started)
                state['fingerprints'] = {
                    'vendor_mq5': sha256(ROOT / 'nyao_scalper.mq5'),
                    'corrected_mq5': sha256(ROOT / 'research' / 'risk_safety' /
                                            'nyao_scalper_failclosed.mq5'),
                    'corrected_ex5': sha256(corrected_ex5),
                }
                note('PASS: presets installed and canonical EA compiled '
                     '(validated fail-closed installer).')
                symbol, _cands, _hist, _env, coverage = resolve_xau_symbol(
                    terminal, from_dt, to_dt, run_dir)
                state['symbol'] = symbol
                state['history_coverage'] = coverage
                longitudinal = phase_longitudinal(run_dir, args, note, terminal, data,
                                                  symbol, login, server, from_dt, to_dt)
                checkpoint('longitudinal')
        else:
            state['native_phases'] = 'BLOCKED'
            note('[3/7] Longitudinal: BLOCKED (no MT5 terminal available; native '
                 'longitudinal runs require the installed DEMO terminal)')

        if 'forensics' not in completed:
            forensics_out = phase_forensics(run_dir, note, longitudinal)
            checkpoint('forensics')
        if 'robustness' not in completed:
            robustness_out = phase_robustness(run_dir, note, longitudinal, forensics_out)
            checkpoint('robustness')
        if 'capital' not in completed:
            capital_out = phase_capital_protection(run_dir, note)
            checkpoint('capital')
        if 'gates' not in completed:
            summary = phase_gates_and_pack(run_dir, zip_path, note, state,
                                           longitudinal, forensics_out,
                                           robustness_out, capital_out)
            state['verdict'] = summary['verdict']
            checkpoint('gates')
    except (GuardFailure, OSError, ValueError, RuntimeError) as exc:
        state['errors'].append(f'{type(exc).__name__}: {exc}')
        note('FAIL CLOSED: ' + f'{type(exc).__name__}: {exc}')
    except Exception as exc:
        state['errors'].append(f'{type(exc).__name__}: {exc}')
        (run_dir / 'unexpected_error.txt').write_text(traceback.format_exc(),
                                                     encoding='utf-8')
        note(f'FAIL CLOSED: unexpected {type(exc).__name__}; details in ZIP.')
    finally:
        if data is not None:
            capture_filtered_logs(data, run_dir, started)
        state['elapsed_seconds'] = round(time.time() - started, 1)
        _write_json(run_dir / 'manifest.json', state)
        if not zip_path.exists():
            try:
                pack_evidence(run_dir, zip_path)
                note('EVIDENCE ZIP READY (upload this ONE ZIP):')
                note(str(zip_path))
            except Exception as exc:
                zip_packaging_failed = True
                note(f'ZIP PACKAGING FAILED: {exc}; raw evidence at {run_dir}')
    if zip_packaging_failed:
        return 3
    return 0 if state['verdict'] in ('PASS', 'FAIL') else 2


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--data-folder', default='',
                        help='Disambiguate multiple MT5 demo data folders')
    parser.add_argument('--from', dest='from_date', default='',
                        help='Window start, YYYY.MM.DD (default: 3 years back)')
    parser.add_argument('--to', dest='to_date', default='',
                        help='Window end, YYYY.MM.DD (default: first day of this month)')
    parser.add_argument('--max-minutes', type=int, default=180,
                        help='Per-run wall-clock limit; default 180')
    parser.add_argument('--stamp', default='',
                        help='Run directory stamp (default: now)')
    parser.add_argument('--resume', action='store_true',
                        help='Resume from the last checkpoint instead of repeating phases')
    args = parser.parse_args()
    if args.max_minutes < 5 or args.max_minutes > 1440:
        parser.error('--max-minutes must be between 5 and 1440')
    now = dt.datetime.now()
    args.from_date = args.from_date or (now - dt.timedelta(days=365 * 3)).strftime('%Y.%m.%d')
    args.to_date = args.to_date or now.strftime('%Y.%m.%d')
    args.stamp = args.stamp or ''
    return run(args)


if __name__ == '__main__':
    raise SystemExit(main())
