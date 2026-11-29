#!/usr/bin/env python3
"""TRADER - ONE-CLICK Quantitative Strategy Reliability & Robustness research.

Entry point: RUN_ROBUSTNESS.bat. The owner runs one BAT file; the workflow
completes and one ZIP (TRADER_ROBUSTNESS_RESULTS.zip) is produced.

Phases (each checkpointed for resumable execution):

  1. Registry      - freeze the research-trial registry (Phase 1).
  2. Evidence audit- audit the repository's own historical evidence: plans,
                     results.csv, equity CSVs, presets, source fingerprints.
  3. Longitudinal  - ONE genuine uninterrupted multi-year Strategy Tester
                     pass (Phase 2): equity, positions, strategy state,
                     compounding and risk exposure are preserved across the
                     whole window. Monthly/quarterly/annual statistics are
                     derived from that single continuous equity series. An
                     independently reset monthly test is NEVER presented as
                     continuous performance. BLOCKED (not fabricated) when
                     MT5 is unavailable or real-tick history is missing.
  4. Forensics     - trade/position forensics (Phase 3) on the native deal
                     ledger and the instrumented-EA diagnostic CSV, with a
                     verified A/A decision-parity gate before any instrumented
                     result is used. Equity metrics from the continuous run.
  5. Robustness    - chronological OOS and walk-forward on the native trade
                     ledger, block-bootstrap Monte Carlo, transaction-cost
                     stress, spread/commission sensitivity, gap/adverse
                     execution scenarios and risk-of-ruin (Phase 5).
                     Approximate statistical simulations are clearly separated
                     from genuine native execution-delay / adverse-execution
                     tests (which require MT5 and are BLOCKED otherwise).
  6. Capital       - capital-protection verification (Phase 6): static
                     fail-closed matrix AND native reproduction of the
                     abstention behaviour. A source-code token alone never
                     PASSes this gate.
  7. Gates & pack  - evaluate the acceptance gates from THIS run's actual
                     evidence (missing evidence = BLOCKED), separate the
                     historical baseline assessment from candidate approval,
                     write the executive summary and package the
                     credential-safe evidence ZIP atomically.

Reuses the complete validated native execution workflow (tools/run_tester.py,
tools/auto_nyao_stop_recovery.py, tools/backtest/nyao_backtest.py): DEMO
verification, exact broker symbol/contract verification, history
synchronization with the tester-only probe, graceful terminal shutdown before
/config, fresh-report verification, real-tick quality and bounded timeouts.
No new platform, no strategy changes. Live trading is never enabled; no
broker orders are sent; the canonical EA and presets stay frozen.

Resumable: after each phase the runner writes ``checkpoint.json``; rerunning
with ``--resume`` restores completed phase outputs from disk and safely
retries BLOCKED native phases (unless ``--no-retry-blocked``).
"""
from __future__ import annotations

import argparse
import calendar
import datetime as dt
import json
import os
import shutil
import sys
import time
import traceback
import zipfile
from pathlib import Path

_TOOLS = Path(__file__).resolve().parents[1]
if str(_TOOLS) not in sys.path:
    sys.path.insert(0, str(_TOOLS))

import auto_nyao_stop_recovery as sr  # validated guard/launch/verify/pack
from auto_nyao_stop_recovery import (ENTRY_CSV, STOP_CSV, GuardFailure,
                                     archive_previous_csvs, capture_filtered_logs,
                                     close_terminal, compare_native_reports,
                                     copy_fresh_csvs, find_mt5,
                                     launch_safe_preflight, pack_evidence,
                                     reopen_terminal, sha256,
                                     verify_demo_after_autostart)
from backtest.nyao_backtest import (EQUITY_LOG, clear_report, common_files,
                                   parse_report, read_equity, save_equity,
                                   set_tester_tab_graph)
from run_tester import (CORRECTED_EXPERT, HISTORY_PROBE_MAX_MINUTES, PRESETS,
                        PRESET_INSTALL_NAMES, REQUIRED_ORIGINAL_SHA,
                        SYMBOL_NAME_RE, execute_run, install_preset,
                        parse_date, recheck_history_after_probe,
                        resolve_xau_symbol, run_risk_safety_installer,
                        tester_history_probe)
from robustness import evidence, forensics, metrics, registry, robustness

ROOT = Path(__file__).resolve().parents[2]
OUTPUT_ROOT = ROOT / 'local_runs' / 'robustness'
ZIP_NAME = 'TRADER_ROBUSTNESS_RESULTS.zip'

PERIOD = 'M5'
MODEL = '4'                                  # every tick based on real ticks
LEVERAGE = '1:100'
CURRENCY = 'USD'
HEALTHY_DEPOSIT = 3000.0
ABSTAIN_DEPOSIT = 100.0                      # native abstention reproduction

DIAGNOSTIC_EXPERT = r'TraderResearch\nyao_scalper_diagnostic'
DIAGNOSTIC_INSTALLER = ROOT / 'tools' / 'install_nyao_diagnostics.ps1'
DIAGNOSTIC_PRESET = 'er015'                  # frozen 172-input preset (A/A parity)

# Longitudinal protocol: ONE uninterrupted pass; period diagnostics are
# derived from the single continuous equity series (no monthly resets).
LONGITUDINAL_SPLIT = 'continuous'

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

PHASE_NAMES = ('registry', 'evidence', 'longitudinal', 'forensics',
               'robustness', 'capital', 'gates')

# Verified native baseline (frozen reference - the historical baseline
# assessment; distinct from candidate approval). Cross-referenced to the
# registry trial 'baseline-canonical-2026-08-10'.
VERIFIED_BASELINE = {
    'registry_trial': 'baseline-canonical-2026-08-10',
    'window': {'from': '2026-08-01', 'to': '2026-10-31'},
    'symbol': 'XAUUSD@', 'period': 'M5', 'tick_model': 'real',
    'deposit_usd': 3000.0, 'leverage': '1:100',
    'net_usd': 113.34, 'trades': 202, 'return_pct': 3.78,
    'max_equity_drawdown_pct': 9.82, 'profit_factor': 1.08,
    'expectancy_usd': 0.56, 'sharpe': 1.10, 'recovery_factor': 0.36,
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


def _period_buckets(rows: list[tuple[dt.datetime, float]],
                    granularity: str) -> dict[str, list[tuple[dt.datetime, float]]]:
    """Group continuous equity rows into monthly/quarterly/annual buckets."""
    buckets: dict[str, list[tuple[dt.datetime, float]]] = {}
    for t, eq in rows:
        if granularity == 'monthly':
            key = f'{t.year:04d}-{t.month:02d}'
        elif granularity == 'quarterly':
            key = f'{t.year:04d}-Q{(t.month - 1) // 3 + 1}'
        else:
            key = f'{t.year:04d}'
        buckets.setdefault(key, []).append((t, eq))
    for v in buckets.values():
        v.sort(key=lambda r: r[0])
    return dict(sorted(buckets.items()))


def _bucket_stats(rows: list[tuple[dt.datetime, float]],
                  trades_in_bucket: int | None) -> dict:
    """Statistics for one continuous-equity bucket (drawdown measured
    against the bucket-start peak, so periods are comparable)."""
    if not rows:
        return {'rows': 0}
    first_eq = rows[0][1]
    last_eq = rows[-1][1]
    peak = first_eq
    max_dd = 0.0
    for _, eq in rows:
        if eq > peak:
            peak = eq
        dd = peak - eq
        if dd > max_dd:
            max_dd = dd
    changes = [rows[i][1] - rows[i - 1][1] for i in range(1, len(rows))]
    out = {
        'rows': len(rows),
        'start_equity': round(first_eq, 2),
        'end_equity': round(last_eq, 2),
        'return_pct': round((last_eq - first_eq) / first_eq * 100.0, 4) if first_eq > 0 else None,
        'max_drawdown_usd': round(max_dd, 2),
        'max_drawdown_pct': round(max_dd / peak * 100.0, 4) if peak > 0 else None,
        'sharpe': metrics.sharpe_ratio(rows),
    }
    if trades_in_bucket is not None:
        out['trades'] = trades_in_bucket
    return out


def _gate_verdict(name: str, value, gate, evidence_ref: str) -> dict:
    """Evaluate one acceptance gate; None value is BLOCKED (no evidence).

    Every verdict carries the evidence reference it was computed from.
    """
    if value is None:
        return {'gate': name, 'value': None, 'threshold': gate,
                'verdict': 'BLOCKED', 'reason': 'no evidence available',
                'evidence': evidence_ref}
    if name == 'oos_profit_factor_min':
        ok = value >= gate
    elif name == 'max_equity_drawdown_pct_max':
        ok = value <= gate
    elif name in ('sharpe_min', 'recovery_factor_min'):
        ok = value >= gate
    elif name == 'expectancy_positive':
        ok = value > 0
    elif name in ('positive_under_cost_stress', 'robust_across_windows',
                  'no_critical_risk_defects'):
        ok = bool(value)
    else:
        return {'gate': name, 'value': value, 'threshold': gate,
                'verdict': 'BLOCKED', 'reason': 'unknown gate',
                'evidence': evidence_ref}
    return {'gate': name, 'value': value, 'threshold': gate,
            'verdict': 'PASS' if ok else 'FAIL', 'evidence': evidence_ref}


def _write_json(path: Path, obj) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, indent=2, ensure_ascii=False, default=str) + '\n',
                    encoding='utf-8')


def _load_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return default


def _atomic_pack(run_dir: Path, zip_path: Path) -> None:
    """Pack the evidence ZIP atomically: write to a temp file, verify, replace."""
    tmp = zip_path.with_name(zip_path.name + '.tmp')
    try:
        pack_evidence(run_dir, tmp)
        with zipfile.ZipFile(tmp) as z:
            bad = z.testzip()
            if bad is not None:
                raise RuntimeError(f'ZIP integrity failure: {bad}')
        os.replace(tmp, zip_path)
    finally:
        if tmp.exists():
            tmp.unlink(missing_ok=True)


def _validate_checkpoint(ck, run_dir: Path):
    """Validate a checkpoint document; returns (completed, blocked, state) or None."""
    if not isinstance(ck, dict):
        return None
    completed = ck.get('completed')
    blocked = ck.get('blocked')
    state = ck.get('state')
    stamp = ck.get('stamp')
    if not isinstance(completed, list) or not isinstance(blocked, list):
        return None
    if not isinstance(state, dict) or stamp != run_dir.name:
        return None
    for phase in completed + blocked:
        if phase not in PHASE_NAMES:
            return None
    return set(completed), set(blocked), state


# --------------------------------------------------------------------------- native setup

def _install_diagnostics(terminal: Path, data: Path, run_dir: Path,
                         started: float) -> dict:
    """Compile the tester-only instrumented EA via its validated installer.

    The installer copies the frozen source/module/preset, invokes MetaEditor
    and records a receipt. It never launches the terminal or sends orders.
    """
    res = sr.subprocess.run(
        ['powershell.exe', '-NoLogo', '-NoProfile', '-NonInteractive',
         '-ExecutionPolicy', 'Bypass', '-File', str(DIAGNOSTIC_INSTALLER),
         '-TerminalPath', str(terminal), '-DataFolder', str(data)],
        capture_output=True, text=True, timeout=600)
    (run_dir / 'compile' / 'diagnostics_install.log').write_text(
        (res.stdout or '') + '\n' + (res.stderr or ''), encoding='utf-8')
    if res.returncode != 0 or 'PASS: compiled research-only EA' not in (res.stdout or ''):
        raise GuardFailure('Diagnostics installer FAILED (compile/verification); '
                           'see compile/diagnostics_install.log')
    folder = ROOT / 'local_runs' / 'diagnostics'
    receipt = None
    if folder.is_dir():
        candidates = sorted((p for p in folder.iterdir() if p.is_dir()),
                            key=lambda p: p.stat().st_mtime, reverse=True)
        for c in candidates:
            r = c / 'receipt.json'
            if r.is_file() and r.stat().st_mtime >= started - 120:
                receipt = _load_json(r, {})
                shutil.copy2(r, run_dir / 'compile' / 'diagnostics_receipt.json')
                break
    ex5 = data / 'MQL5' / 'Experts' / 'TraderResearch' / 'nyao_scalper_diagnostic.ex5'
    if not ex5.is_file() or ex5.stat().st_size < 512:
        raise GuardFailure('Diagnostic EX5 missing or empty after the validated installer')
    return {'ex5_sha256': sha256(ex5), 'receipt': receipt}


def _native_setup(args, run_dir: Path, note, started: float) -> dict:
    """Reuse the complete validated RUN_TESTER native execution workflow.

    DEMO verification, exact broker symbol/contract verification, history
    synchronization with the tester-only probe, preset installation,
    compilation of the canonical and diagnostic EAs, and a graceful terminal
    shutdown before the /config passes.
    """
    terminal, data = find_mt5(args.data_folder)
    auto_started = launch_safe_preflight(terminal, run_dir)
    login, server = verify_demo_after_autostart(terminal, data, auto_started)
    from_dt = parse_date(args.from_date)
    to_dt = parse_date(args.to_date)
    symbol, candidates, history, env, coverage = resolve_xau_symbol(
        terminal, from_dt, to_dt, run_dir)
    (run_dir / 'environment').mkdir(parents=True, exist_ok=True)
    _write_json(run_dir / 'environment' / 'symbol_specs.json',
                {'selected': symbol, 'candidates': candidates, 'environment': env})
    if not coverage['ok']:
        # Chart-history availability differs from tester historical-data
        # availability: ONE isolated tester-only probe, then re-verify.
        note('  Chart-history coverage incomplete; running an isolated '
             'tester-only history synchronization probe...')
        probe = tester_history_probe(
            terminal, data, run_dir, args.stamp, symbol, login, server,
            from_dt, to_dt, min(args.max_minutes, HISTORY_PROBE_MAX_MINUTES))
        env['history_probe'] = probe
        if not auto_started:
            reopen_terminal(terminal)
        login, server = verify_demo_after_autostart(terminal, data, auto_started)
        coverage, env_update = recheck_history_after_probe(
            terminal, symbol, from_dt, to_dt, run_dir)
        env.update(env_update)
        if not coverage['ok']:
            raise GuardFailure(
                'XAUUSD M5 history could not be synchronized even after the '
                'isolated tester-only probe; full diagnostics in environment/')
    # Hash-pinned preset installation.
    for key, src in PRESETS.items():
        if not src.is_file():
            raise GuardFailure(f'Required preset missing: {src}')
        install_preset(data, src, PRESET_INSTALL_NAMES[key])
    # Compile the canonical fail-closed EA via the validated installer.
    corrected_ex5 = run_risk_safety_installer(terminal, data, run_dir, started)
    # Compile the tester-only instrumented EA via its validated installer.
    diagnostics = _install_diagnostics(terminal, data, run_dir, started)
    # Graceful shutdown before the /config passes (ShutdownTerminal=1 per pass).
    if not close_terminal(terminal, wait_s=120):
        raise GuardFailure('Running DEMO MT5 could not close gracefully; no forced shutdown')
    return {
        'terminal': terminal, 'data': data, 'login': login, 'server': server,
        'symbol': symbol, 'candidates': candidates, 'env': env,
        'coverage': coverage, 'auto_started': auto_started,
        'corrected_ex5': corrected_ex5, 'diagnostics': diagnostics,
    }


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
    _write_json(run_dir / 'evidence_audit.json', audit)
    return audit


def _run_native_pass(native: dict, run_dir: Path, args, run_def: dict,
                     from_dt, to_dt, minutes: int, note, label: str):
    """Execute one native tester pass with one bounded retry on no_report."""
    run_args = argparse.Namespace(**vars(args))
    run_args.max_minutes = minutes
    record, status = execute_run(native['terminal'], native['data'], run_def,
                                 run_dir, args.stamp, run_args, native['symbol'],
                                 native['login'], native['server'], from_dt, to_dt)
    if status == 'no_report':
        note(f'  {label}: no_report - one bounded retry...')
        record, status = execute_run(native['terminal'], native['data'], run_def,
                                     run_dir, args.stamp, run_args, native['symbol'],
                                     native['login'], native['server'], from_dt, to_dt,
                                     attempt=2)
    return record, status


def phase_longitudinal(run_dir: Path, args, note, native: dict,
                       from_dt, to_dt) -> dict:
    """Phase 2: ONE genuine uninterrupted continuous-capital backtest.

    A single Strategy Tester pass over the whole window preserves equity,
    positions, strategy state, compounding and risk exposure. Monthly,
    quarterly and annual statistics are derived from that one continuous
    equity series. Independently reset monthly tests are never stitched into
    a fake continuous series. Any failure is reported BLOCKED, never
    fabricated or silently substituted.
    """
    out_dir = run_dir / 'longitudinal'
    out_dir.mkdir(parents=True, exist_ok=True)
    state = {
        'protocol': 'single uninterrupted Strategy Tester pass over the whole '
                    'window; equity/positions/strategy state/compounding/risk '
                    'exposure preserved; period statistics derived from the one '
                    'continuous equity series',
        'window': [f'{from_dt:%Y-%m-%d}', f'{to_dt:%Y-%m-%d}'],
        'runs': {}, 'blocked': [], 'status': 'BLOCKED',
    }
    run_def = {'key': 'longitudinal_continuous',
               'label': 'Continuous-capital longitudinal (single uninterrupted pass)',
               'expert': CORRECTED_EXPERT, 'preset': 'default',
               'deposit': HEALTHY_DEPOSIT}
    record, status = _run_native_pass(native, run_dir, args, run_def, from_dt, to_dt,
                                      args.longitudinal_minutes, note, 'longitudinal')
    if status != 'ok' or record is None:
        state['blocked'].append({'phase': 'longitudinal', 'status': status,
                                 'reason': 'native continuous pass did not complete '
                                           '(timeout/no fresh report); not fabricated'})
        _write_json(out_dir / 'longitudinal.json', state)
        note(f'[3/7] Longitudinal: BLOCKED ({status}); no continuous-capital '
             'evidence generated.')
        return state
    state['runs']['continuous'] = {
        'metrics': record['metrics'], 'report_path': record['report_path'],
        'inputs': record.get('inputs', {}),
    }
    note(f'  continuous pass: net {record["metrics"]["net"]:.2f}, '
         f'trades {record["metrics"]["trades"]}')

    # Continuous equity series from the EA's own equity log (single pass).
    eq_file = run_dir / 'runs' / 'longitudinal_continuous' / 'equity.csv'
    equity_rows: list[tuple[dt.datetime, float]] = []
    if eq_file.is_file():
        try:
            equity_rows = evidence.load_equity_series(eq_file)
            state['equity_file'] = str(eq_file)
        except ValueError as exc:
            state['blocked'].append({'phase': 'longitudinal',
                                     'status': f'equity parse: {exc}'})
    if equity_rows:
        state['continuous_equity_rows'] = len(equity_rows)
        discontinuities = evidence.equity_discontinuity_check(equity_rows)
        state['equity_discontinuities'] = discontinuities
        if discontinuities:
            state['blocked'].append({
                'phase': 'longitudinal',
                'status': f'{len(discontinuities)} equity discontinuities - balance '
                          f'resets or data gaps; continuous-capital protocol violated'})
    else:
        state['blocked'].append({'phase': 'longitudinal',
                                 'status': 'no continuous equity log available'})

    # Native trade ledger from the same report (per-trade P&L, not totals).
    trade_ledger = None
    try:
        trade_ledger = evidence.parse_native_deal_ledger(record['report_path'])
        state['trade_ledger_trades'] = len(trade_ledger)
        state['trade_ledger_net_usd'] = round(
            sum(r['net_profit_usd'] for r in trade_ledger), 2)
    except ValueError as exc:
        state['trade_ledger_error'] = str(exc)

    # Period statistics derived from the single continuous series.
    period_stats = {}
    if equity_rows:
        ledger_by_time = {}
        if trade_ledger:
            for r in trade_ledger:
                if r['entry_time'] is not None:
                    ledger_by_time[r['entry_time']] = ledger_by_time.get(r['entry_time'], 0) + 1
        for granularity in ('monthly', 'quarterly', 'annual'):
            buckets = _period_buckets(equity_rows, granularity)
            stats = {}
            for key, rows in buckets.items():
                trades = None
                if trade_ledger:
                    trades = sum(1 for r in trade_ledger
                                 if r['entry_time'] is not None and _in_bucket(r['entry_time'], key, granularity))
                stats[key] = _bucket_stats(rows, trades)
            period_stats[granularity] = stats
    state['period_statistics'] = period_stats
    state['status'] = 'completed' if (equity_rows and not state['equity_discontinuities']
                                      and not state['blocked']) else 'BLOCKED'
    _write_json(out_dir / 'longitudinal.json', state)
    note(f'[3/7] Longitudinal: {state["status"]} - '
         f'{state.get("continuous_equity_rows", 0)} continuous equity rows, '
         f'{state.get("trade_ledger_trades", 0)} trades, '
         f'{len(state["blocked"])} block(s).')
    return state


def _in_bucket(t: dt.datetime, key: str, granularity: str) -> bool:
    if granularity == 'monthly':
        return f'{t.year:04d}-{t.month:02d}' == key
    if granularity == 'quarterly':
        return f'{t.year:04d}-Q{(t.month - 1) // 3 + 1}' == key
    return f'{t.year:04d}' == key


def phase_forensics(run_dir: Path, note, longitudinal: dict, native: dict | None) -> dict:
    """Phase 3: trade/position forensics on actual native evidence.

    Instrumented-EA diagnostics are used ONLY after a verified A/A
    decision-parity gate (canonical vs diagnostic deal ledger must match
    exactly). Otherwise trade-level forensics run on the native deal ledger
    with explicitly documented field limitations, and instrumented fields
    (MFE/MAE/spread/exit reason) are reported BLOCKED.
    """
    out = {'available': False, 'reason': None, 'analyses': {}}
    # 1. A/A parity + instrumented forensics (requires the diagnostic pass).
    aa = {'status': 'BLOCKED', 'reason': 'diagnostic A/A run not performed'}
    instrumented = {'available': False, 'reason': 'no verified instrumented evidence'}
    if native is not None:
        diag_run = longitudinal.get('runs', {}).get('diagnostic')
        ctrl_run = longitudinal.get('runs', {}).get('aa_control')
        if diag_run and ctrl_run:
            try:
                parity = compare_native_reports(
                    Path(ctrl_run['report_path']), Path(diag_run['report_path']))
                aa = {'status': 'PASS' if parity['exact_native_deal_parity'] else 'FAIL',
                      **parity}
                if parity['exact_native_deal_parity']:
                    entry_csv = run_dir / 'runs' / 'forensics_diagnostic' / ENTRY_CSV
                    if entry_csv.is_file():
                        try:
                            records = forensics.load_diagnostic_csv(entry_csv)
                            instrumented = {'available': True,
                                            'analysis': forensics.analyze_trades(records),
                                            'trades': len(records)}
                        except ValueError as exc:
                            instrumented = {'available': False,
                                            'reason': f'diagnostic CSV unreadable: {exc}'}
                    else:
                        instrumented = {'available': False,
                                        'reason': 'diagnostic CSV not captured'}
                else:
                    instrumented = {'available': False,
                                    'reason': 'A/A parity FAILED; instrumented data not used'}
            except GuardFailure as exc:
                aa = {'status': 'BLOCKED', 'reason': str(exc)}
    out['aa_parity'] = aa
    out['analyses']['instrumented'] = instrumented

    # 2. Native deal-ledger forensics (canonical continuous run).
    ledger = longitudinal.get('trade_ledger')
    if ledger:
        out['analyses']['native_deal_ledger'] = forensics.analyze_trades(ledger)
        out['native_deal_ledger_trades'] = len(ledger)
        out['available'] = True
        out['reason'] = None
    else:
        out['reason'] = ('no native trade ledger (longitudinal BLOCKED or ledger '
                         'unparseable)')

    # 3. Equity metrics from the continuous series.
    equity_rows = []
    eq_file = longitudinal.get('equity_file')
    if eq_file:
        try:
            equity_rows = evidence.load_equity_series(Path(eq_file))
        except ValueError:
            equity_rows = []
    if equity_rows:
        out['equity_metrics'] = {
            'max_drawdown_pct': metrics.max_equity_drawdown_pct(equity_rows),
            'sharpe': metrics.sharpe_ratio(equity_rows),
            'recovery_factor': metrics.recovery_factor(equity_rows),
            'return_pct': metrics.equity_return_pct(equity_rows, HEALTHY_DEPOSIT),
            'annualized_return_pct': metrics.equity_annualized_return_pct(equity_rows, HEALTHY_DEPOSIT),
            'volatility_pct': metrics.equity_volatility_pct(equity_rows),
            'rows': len(equity_rows),
        }
    (run_dir / 'forensics').mkdir(parents=True, exist_ok=True)
    _write_json(run_dir / 'forensics' / 'forensics.json', out)
    note(f'[4/7] Forensics: {"available" if out["available"] else "BLOCKED"} '
         f'({out.get("reason") or "native ledger + instrumented A/A"})')
    return out


def _mean(values: list[float]) -> float | None:
    vals = [v for v in values if v is not None]
    return sum(vals) / len(vals) if vals else None


def phase_robustness(run_dir: Path, note, longitudinal: dict,
                     forensics_out: dict) -> dict:
    """Phase 5: genuine robustness validation on the native trade ledger.

    Trade-level statistics (expectancy, PF, block-bootstrap, drawdown
    distributions, risk of ruin, cost sensitivity, consecutive losses,
    concentration) are computed from the verified per-trade P&L - never from
    monthly net totals. Approximate statistical simulations are separated
    from genuine native execution-delay / adverse-execution tests.
    """
    out = {'available': False, 'reason': None}
    ledger = longitudinal.get('trade_ledger')
    net_pl = [r['net_profit_usd'] for r in ledger] if ledger else []
    # Evidence-derived per-trade cost (commission + swap) - nonzero where the
    # ledger carries it; never a fabricated zero.
    cost_per_trade = None
    if ledger:
        costs = [abs(r.get('commission_usd', 0.0)) + abs(r.get('swap_usd', 0.0))
                 for r in ledger]
        mean_cost = _mean(costs)
        if mean_cost is not None and mean_cost > 0:
            cost_per_trade = round(mean_cost, 4)
    out['cost_per_trade_usd'] = cost_per_trade
    out['cost_basis'] = (
        'mean |commission| + |swap| per trade from the native deal ledger'
        if cost_per_trade is not None else
        'native deal ledger unavailable or carries no commission/swap columns')

    # Spread/commission sensitivity needs the instrumented spread field.
    spread_cost = commission = None
    instrumented = (forensics_out.get('analyses', {}) or {}).get('instrumented', {})
    if instrumented.get('available'):
        recs = instrumented.get('records')
        if recs:
            spreads = [r['entry_spread_points'] for r in recs
                       if r.get('entry_spread_points') is not None]
            if spreads:
                # XAUUSD point value: 1 point = $0.01 per ounce; 0.01 lot =
                # 1 oz, so 1 point on 0.01 lot = $0.01. Spread cost per trade
                # in USD = spread_points * 0.01 * volume_oz.
                spread_cost = round(_mean(spreads) * 0.01, 4)
            commission = cost_per_trade

    equity_rows = []
    eq_file = longitudinal.get('equity_file')
    if eq_file:
        try:
            equity_rows = evidence.load_equity_series(Path(eq_file))
        except ValueError:
            equity_rows = []
    equity_changes = ([equity_rows[i][1] - equity_rows[i - 1][1]
                       for i in range(1, len(equity_rows))] if equity_rows else None)

    if not net_pl:
        out['reason'] = 'no native trade ledger (longitudinal BLOCKED)'
        out['analyses'] = {k: {'available': False,
                               'reason': 'no native trade ledger'}
                           for k in ('trade_stats', 'chronological_trade_split',
                                     'walk_forward_trades', 'block_bootstrap_trades',
                                     'cost_stress', 'execution_delay',
                                     'spread_commission_sensitivity',
                                     'gap_adverse_execution', 'risk_of_ruin',
                                     'consecutive_losses', 'trade_concentration')}
    else:
        trade_stats = metrics.trade_stats(net_pl)
        # Genuine chronological validation on the ordered trade ledger.
        train, test = robustness.split_chronological(net_pl)
        oos = {
            'train_trades': len(train), 'test_trades': len(test),
            'train_net': round(sum(train), 2) if train else None,
            'test_net': round(sum(test), 2) if test else None,
            'train_pf': metrics.profit_factor(train),
            'test_pf': metrics.profit_factor(test),
            'test_expectancy': metrics.expectancy(test),
            'note': 'chronological split of the native trade ledger by trade order',
        }
        wf = robustness.walk_forward(net_pl, initial_train=max(6, len(net_pl) // 3))
        out['analyses'] = {
            'trade_stats': trade_stats,
            'chronological_trade_split': oos,
            'walk_forward_trades': wf,
            'block_bootstrap_trades': robustness.block_bootstrap_trades(net_pl),
            'equity_block_bootstrap': (
                robustness.block_bootstrap_equity(equity_changes)
                if equity_changes else {'available': False,
                                        'reason': 'no continuous equity series'}),
            'equity_drawdown_distribution': (
                robustness.equity_drawdown_distribution(equity_rows)
                if equity_rows else {'available': False,
                                     'reason': 'no continuous equity series'}),
            'cost_stress': (robustness.cost_stress(net_pl, cost_per_trade)
                            if cost_per_trade else
                            {'available': False,
                             'reason': 'no evidence-derived per-trade cost'}),
            'execution_delay': robustness.execution_delay(net_pl),
            'spread_commission_sensitivity': (
                robustness.spread_commission_sensitivity(net_pl, spread_cost, commission)
                if (spread_cost or commission) else
                {'available': False,
                 'reason': 'no instrumented spread/commission evidence'}),
            'gap_adverse_execution': robustness.gap_adverse_execution(net_pl),
            'risk_of_ruin': (robustness.risk_of_ruin(net_pl, HEALTHY_DEPOSIT)
                             if net_pl else {'available': False,
                                             'reason': 'no trade ledger'}),
            'consecutive_losses': {
                'max_consecutive_losses': metrics.max_consecutive_losses(net_pl),
                'loss_clustering': metrics.loss_clustering(net_pl),
            },
            'trade_concentration': metrics.top_trade_concentration(net_pl),
        }
        out['available'] = True
        out['reason'] = None
    # Genuine native execution-delay / adverse-execution tests require MT5.
    out['native_execution_tests'] = {
        'status': 'BLOCKED' if native_execution_blocked(longitudinal) else 'planned',
        'reason': 'genuine execution-delay and adverse-execution scenarios require a '
                  'native MT5 run with controlled execution conditions; the statistical '
                  'execution_delay / gap_adverse_execution simulations above are '
                  'approximate and are NOT native execution tests',
    }
    (run_dir / 'robustness').mkdir(parents=True, exist_ok=True)
    _write_json(run_dir / 'robustness' / 'robustness.json', out)
    note(f'[5/7] Robustness: {"available" if out["available"] else "BLOCKED"} '
         f'({out.get("reason") or "trade-ledger analysis complete"})')
    return out


def native_execution_blocked(longitudinal: dict) -> bool:
    """True when no native continuous pass completed (execution tests blocked)."""
    return longitudinal.get('status') != 'completed'


def phase_capital_protection(run_dir: Path, note, native: dict | None) -> dict:
    """Phase 6: capital-protection verification.

    Static verification of the fail-closed risk-sizing matrix plus NATIVE
    reproduction of the abstention behaviour (tiny deposit must abstain).
    The static matrix alone never PASSes the critical-risk gate: the gate
    requires the native reproduction as well.
    """
    out = {'static_checks': {}, 'native_checks': {}}
    vendor = ROOT / 'nyao_scalper.mq5'
    corrected = ROOT / 'research' / 'risk_safety' / 'nyao_scalper_failclosed.mq5'
    out['static_checks']['vendor_sha256'] = sha256(vendor)
    out['static_checks']['corrected_sha256'] = sha256(corrected)
    out['static_checks']['vendor_in_required_sha'] = sha256(vendor) in REQUIRED_ORIGINAL_SHA
    corrected_text = corrected.read_text(encoding='utf-8', errors='ignore')
    out['static_checks']['failclosed_gate_present'] = (
        'sized < 0' in corrected_text and 'return false' in corrected_text)
    vendor_text = vendor.read_text(encoding='utf-8', errors='ignore')
    out['static_checks']['vendor_has_failopen'] = 'if(sized < 0) return true;' in vendor_text
    for token in ('RiskSizedLot', 'ApplyRiskSizing', 'MaxRiskPerTradePct'):
        out['static_checks'][f'contains_{token}'] = token in corrected_text

    if native is not None:
        # Native reproduction: tiny deposit must abstain (fail-closed gate
        # fires); the healthy-deposit continuous run already trades.
        abstain_run = {'key': 'capital_abstain',
                       'label': 'Capital protection: tiny deposit (must abstain)',
                       'expert': CORRECTED_EXPERT, 'preset': 'default',
                       'deposit': ABSTAIN_DEPOSIT}
        from_dt, to_dt = native['from_dt'], native['to_dt']
        record, status = _run_native_pass(native, run_dir, native['args'],
                                         abstain_run, from_dt, to_dt,
                                         native['args'].max_minutes, note, 'abstain')
        if status == 'ok' and record is not None:
            abstained = record['metrics']['trades'] == 0
            out['native_checks']['abstention_reproduction'] = {
                'status': 'PASS' if abstained else 'FAIL',
                'deposit_usd': ABSTAIN_DEPOSIT,
                'trades': record['metrics']['trades'],
                'reason': 'tiny deposit must produce zero trades (fail-closed gate)',
            }
        else:
            out['native_checks']['abstention_reproduction'] = {
                'status': 'BLOCKED', 'reason': f'native abstention run {status}'}
        for name in ('min_lot_restriction', 'stop_loss_validity',
                     'exposure_and_margin', 'restart_recovery',
                     'duplicate_order_prevention', 'disconnection_handling'):
            out['native_checks'][name] = {'status': 'BLOCKED',
                                          'reason': 'requires a dedicated native MT5 scenario'}
    else:
        out['native_checks'] = {
            'abstention_reproduction': {
                'status': 'BLOCKED',
                'reason': 'native MT5 unavailable; static matrix verified only'},
            'min_lot_restriction': {'status': 'BLOCKED', 'reason': 'requires native MT5 run'},
            'stop_loss_validity': {'status': 'BLOCKED', 'reason': 'requires native MT5 run'},
            'exposure_and_margin': {'status': 'BLOCKED', 'reason': 'requires native MT5 run'},
            'restart_recovery': {'status': 'BLOCKED', 'reason': 'requires native MT5 run'},
            'duplicate_order_prevention': {'status': 'BLOCKED', 'reason': 'requires native MT5 run'},
            'disconnection_handling': {'status': 'BLOCKED', 'reason': 'requires native MT5 run'},
        }
    _write_json(run_dir / 'capital_protection.json', out)
    note(f'[6/7] Capital protection: static matrix verified; native abstention '
         f'{out["native_checks"]["abstention_reproduction"]["status"]}.')
    return out


def _baseline_assessment() -> dict:
    """Historical baseline assessment from the verified native baseline.

    This is the assessment of the FROZEN historical baseline - distinct from
    candidate approval, which is computed from this run's new evidence.
    """
    b = VERIFIED_BASELINE
    gate_values = {
        'oos_profit_factor_min': b['profit_factor'],
        'max_equity_drawdown_pct_max': b['max_equity_drawdown_pct'],
        'sharpe_min': b['sharpe'],
        'recovery_factor_min': b['recovery_factor'],
        'expectancy_positive': b['expectancy_usd'] > 0,
    }
    gates = [_gate_verdict(name, value, GATES[name],
                           f"registry trial {b['registry_trial']} (verified native baseline)")
             for name, value in gate_values.items()]
    return {'registry_trial': b['registry_trial'], 'metrics': b, 'gates': gates}


def phase_gates_and_pack(run_dir: Path, zip_path: Path, note, state,
                         longitudinal, forensics_out, robustness_out,
                         capital_out) -> dict:
    """Phase 7: evidence-driven gates, executive summary, atomic ZIP."""
    analyses = robustness_out.get('analyses', {}) or {}
    eq_metrics = forensics_out.get('equity_metrics', {}) or {}
    ledger_trades = longitudinal.get('trade_ledger_trades')

    # Evidence-linked gate values computed from THIS run's actual evidence.
    oos = analyses.get('chronological_trade_split', {}) or {}
    cost_stress = analyses.get('cost_stress', {}) or {}
    wf = analyses.get('walk_forward_trades', []) or []
    trade_stats = analyses.get('trade_stats', {}) or {}
    capital_native = capital_out.get('native_checks', {}) or {}

    # Moderate cost stress = 1.5x the evidence-derived per-trade cost.
    moderate = cost_stress.get('scenarios', {}).get('1.5x', {}) or {}
    positive_under_stress = (moderate.get('net_usd', 0.0) > 0
                             if moderate else None)

    # Robustness across windows: walk-forward test periods must mostly agree
    # with the training-period sign, and the OOS test block must be non-empty.
    if wf and oos.get('test_trades'):
        matches = sum(1 for w in wf if w.get('test_period_sign_matches_train'))
        robust = (matches / len(wf) >= 0.5) and oos.get('test_trades', 0) > 0
    else:
        robust = None

    # Critical risk: static matrix AND native abstention reproduction.
    static_ok = capital_out['static_checks'].get('failclosed_gate_present', False)
    abstain = capital_native.get('abstention_reproduction', {}) or {}
    if abstain.get('status') == 'PASS':
        no_defects = bool(static_ok and abstain.get('status') == 'PASS')
    elif abstain.get('status') == 'FAIL':
        no_defects = False
    else:
        no_defects = None  # native not reproduced -> BLOCKED, never PASS on token

    gate_inputs = {
        'oos_profit_factor_min': (oos.get('test_pf'),
                                  'robustness.json:chronological_trade_split (native trade ledger)'),
        'max_equity_drawdown_pct_max': (eq_metrics.get('max_drawdown_pct'),
                                        'forensics.json:equity_metrics (continuous equity series)'),
        'sharpe_min': (eq_metrics.get('sharpe'),
                       'forensics.json:equity_metrics (continuous equity series)'),
        'recovery_factor_min': (eq_metrics.get('recovery_factor'),
                                'forensics.json:equity_metrics (continuous equity series)'),
        'expectancy_positive': (trade_stats.get('expectancy'),
                                'robustness.json:trade_stats (native trade ledger)'),
        'positive_under_cost_stress': (positive_under_stress,
                                       'robustness.json:cost_stress 1.5x (evidence-derived cost)'),
        'robust_across_windows': (robust,
                                  'robustness.json:walk_forward_trades + chronological_trade_split'),
        'no_critical_risk_defects': (no_defects,
                                     'capital_protection.json:static_checks + native abstention reproduction'),
    }
    gates = [_gate_verdict(name, value, GATES[name], ref)
             for name, (value, ref) in gate_inputs.items()]
    verdicts = [g['verdict'] for g in gates]
    overall = 'PASS' if all(v == 'PASS' for v in verdicts) else (
        'BLOCKED' if any(v == 'BLOCKED' for v in verdicts) else 'FAIL')

    baseline = _baseline_assessment()
    summary = {
        'program': 'TRADER Quantitative Strategy Reliability & Robustness Program',
        'verdict': overall,
        'live_trading_permitted': False,
        'candidate_approval': {
            'gates': gates,
            'evidence_basis': 'all gate values computed from this run\'s actual '
                              'research evidence; missing evidence is BLOCKED',
        },
        'baseline_assessment': baseline,
        'limitations': [
            'Gate values are computed from this run\'s evidence; missing evidence is '
            'reported BLOCKED, never fabricated.',
            'The historical baseline assessment is separate from candidate approval; '
            'the verified baseline does NOT meet the proposed research thresholds '
            '(PF 1.08 < 1.30, Sharpe 1.10 < 1.50, Recovery 0.36 < 2.0). Per the program '
            'rules, no candidate is forced to win.',
            'Historical results are not a guarantee of future profits.',
        ],
    }
    _write_json(run_dir / 'executive_summary.json', summary)
    _write_summary_md(run_dir, summary, state, longitudinal, forensics_out,
                      robustness_out, capital_out)
    note(f'[7/7] Candidate approval: {overall} '
         f'({sum(1 for v in verdicts if v == "PASS")} PASS, '
         f'{sum(1 for v in verdicts if v == "FAIL")} FAIL, '
         f'{sum(1 for v in verdicts if v == "BLOCKED")} BLOCKED)')
    _atomic_pack(run_dir, zip_path)
    note('EVIDENCE ZIP READY (upload this ONE ZIP):')
    note(str(zip_path))
    return summary


def _write_summary_md(run_dir: Path, summary, state, longitudinal,
                      forensics_out, robustness_out, capital_out) -> None:
    lines = [
        '# TRADER Robustness Research - Executive Summary',
        '',
        f"**Candidate approval: {summary['verdict']}**  |  Live trading: LOCKED  |  Date: {state['date']}",
        '',
        '## Candidate approval (computed from this run\'s evidence)',
        '',
        '| Gate | Value | Threshold | Verdict | Evidence |',
        '|---|---:|---:|---|---|',
    ]
    for g in summary['candidate_approval']['gates']:
        lines.append(f"| {g['gate']} | {g['value']} | {g['threshold']} | {g['verdict']} | {g['evidence']} |")
    lines += [
        '',
        '## Historical baseline assessment (frozen reference - separate from approval)',
        '',
        f"- Registry trial: {summary['baseline_assessment']['registry_trial']}",
        f"- Net ${summary['baseline_assessment']['metrics']['net_usd']}, "
        f"{summary['baseline_assessment']['metrics']['trades']} trades, "
        f"PF {summary['baseline_assessment']['metrics']['profit_factor']}, "
        f"max DD {summary['baseline_assessment']['metrics']['max_equity_drawdown_pct']}%, "
        f"Sharpe {summary['baseline_assessment']['metrics']['sharpe']}, "
        f"Recovery Factor {summary['baseline_assessment']['metrics']['recovery_factor']}",
        '',
        '| Baseline gate | Value | Threshold | Verdict |',
        '|---|---:|---:|---|',
    ]
    for g in summary['baseline_assessment']['gates']:
        lines.append(f"| {g['gate']} | {g['value']} | {g['threshold']} | {g['verdict']} |")
    lines += [
        '',
        '## Limitations (explicit)',
        '',
    ]
    for lim in summary['limitations']:
        lines.append(f'- {lim}')
    lines += [
        '',
        '## Longitudinal status (continuous-capital protocol)',
        '',
        f"- Protocol: {longitudinal.get('protocol', 'n/a')}",
        f"- Status: {longitudinal.get('status', 'BLOCKED')}",
        f"- Continuous equity rows: {longitudinal.get('continuous_equity_rows', 0)}",
        f"- Native trade-ledger trades: {longitudinal.get('trade_ledger_trades', 0)}",
        f"- Blocked items: {len(longitudinal.get('blocked', []))}",
        '',
        '## Capital protection',
        '',
        f"- Static fail-closed matrix verified: "
        f"{capital_out['static_checks'].get('failclosed_gate_present')}",
        f"- Native abstention reproduction: "
        f"{capital_out['native_checks'].get('abstention_reproduction', {}).get('status', 'BLOCKED')}",
        '',
        '## Reproducibility',
        '',
        f"- Registry fingerprint: {state.get('registry_fingerprint', 'n/a')}",
        f"- Window: {state.get('window')}",
        '- All settings, presets and source fingerprints are hash-pinned in the ZIP.',
    ]
    (run_dir / 'EXECUTIVE_SUMMARY.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')


# --------------------------------------------------------------------------- main

def _restore_outputs(run_dir: Path, completed: set, note) -> dict:
    """Restore completed phase outputs from disk on resume."""
    out = {}
    if 'registry' in completed:
        out['registry'] = _load_json(run_dir / 'registry' / 'trial_registry.json', {})
    if 'evidence' in completed:
        out['evidence_audit'] = _load_json(run_dir / 'evidence_audit.json', {})
    if 'longitudinal' in completed:
        out['longitudinal'] = _load_json(run_dir / 'longitudinal' / 'longitudinal.json', {})
    if 'forensics' in completed:
        out['forensics'] = _load_json(run_dir / 'forensics' / 'forensics.json', {})
    if 'robustness' in completed:
        out['robustness'] = _load_json(run_dir / 'robustness' / 'robustness.json', {})
    if 'capital' in completed:
        out['capital'] = _load_json(run_dir / 'capital_protection.json', {})
    if out:
        note(f'Restored {len(out)} completed phase output(s) from disk.')
    return out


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

    # Resume support: validated checkpoint, restored outputs, blocked retry.
    completed: set[str] = set()
    blocked: set[str] = set()
    skip: set[str] = set()
    if args.resume and checkpoint_path.is_file():
        ck = _load_json(checkpoint_path, None)
        parsed = _validate_checkpoint(ck, run_dir)
        if parsed is None:
            note('Checkpoint invalid or unreadable; starting fresh.')
        else:
            completed, blocked, ck_state = parsed
            state.update({k: v for k, v in ck_state.items() if k not in state})
            if args.no_retry_blocked:
                skip = set(blocked)
                note(f'Resuming from checkpoint: completed {sorted(completed)}, '
                     f'blocked (not retried) {sorted(skip)}.')
            else:
                note(f'Resuming from checkpoint: completed {sorted(completed)}, '
                     f'blocked (will retry) {sorted(blocked)}.')
            outputs = _restore_outputs(run_dir, completed, note)
            longitudinal = outputs.get('longitudinal', {})
            forensics_out = outputs.get('forensics', {})
            robustness_out = outputs.get('robustness', {})
            capital_out = outputs.get('capital', {})
    else:
        longitudinal = forensics_out = robustness_out = capital_out = {}

    def _due(phase: str) -> bool:
        return phase not in completed and phase not in skip

    def checkpoint(phase: str) -> None:
        completed.add(phase)
        blocked.discard(phase)
        skip.discard(phase)
        _write_json(checkpoint_path, {'completed': sorted(completed),
                                      'blocked': sorted(blocked),
                                      'stamp': run_dir.name, 'state': state})

    def mark_blocked(phase: str) -> None:
        blocked.add(phase)
        _write_json(checkpoint_path, {'completed': sorted(completed),
                                      'blocked': sorted(blocked),
                                      'stamp': run_dir.name, 'state': state})

    terminal = data = None
    native: dict | None = None
    was_running = auto_started = closed_for_test = False
    zip_packaging_failed = False
    native_phases_attempted = False
    try:
        if sha256(ROOT / 'nyao_scalper.mq5') not in REQUIRED_ORIGINAL_SHA:
            raise GuardFailure('Original vendor EA checksum drifted; no run permitted')

        if _due('registry'):
            reg = phase_registry(run_dir, note)
            state['registry_fingerprint'] = reg['summary']['fingerprint']
            checkpoint('registry')
        if _due('evidence'):
            state['evidence_audit'] = phase_evidence_audit(run_dir, note)
            checkpoint('evidence')

        # Native setup reuses the complete validated RUN_TESTER workflow.
        native_phases_attempted = True
        try:
            from_dt = parse_date(args.from_date)
            to_dt = parse_date(args.to_date)
            native = _native_setup(args, run_dir, note, started)
            native['args'] = args
            native['from_dt'] = from_dt
            native['to_dt'] = to_dt
            state['terminal'] = str(native['terminal'])
            state['data_folder'] = str(native['data'])
            state['demo_verified'] = True
            state['demo_server'] = native['server']
            state['symbol'] = native['symbol']
            state['symbol_candidates'] = native['candidates']
            state['environment'] = native['env']
            state['history_coverage'] = native['coverage']
            state['presets'] = {k: sha256(v) for k, v in PRESETS.items()}
            state['fingerprints'] = {
                'vendor_mq5': sha256(ROOT / 'nyao_scalper.mq5'),
                'corrected_mq5': sha256(ROOT / 'research' / 'risk_safety' /
                                        'nyao_scalper_failclosed.mq5'),
                'corrected_ex5': sha256(native['corrected_ex5']),
                'diagnostic_ex5': sha256(
                    native['data'] / 'MQL5' / 'Experts' / 'TraderResearch' /
                    'nyao_scalper_diagnostic.ex5'),
            }
            state['window_fingerprint'] = sha256(
                json.dumps([args.from_date, args.to_date, PERIOD, MODEL,
                            HEALTHY_DEPOSIT, native['symbol']], sort_keys=True).encode())
            was_running = True
            closed_for_test = True
            note('PASS: native workflow verified (DEMO, symbol/contract, history, '
                 'compile, terminal shutdown).')
        except GuardFailure as exc:
            note(f'Native MT5 unavailable: {exc}')
            state['native_status'] = 'BLOCKED'
            state['native_reason'] = str(exc)
            native = None

        # --- Phase 3: longitudinal (single continuous pass) + A/A parity runs
        if native is not None:
            if _due('longitudinal'):
                from_dt, to_dt = native['from_dt'], native['to_dt']
                longitudinal = phase_longitudinal(run_dir, args, note, native,
                                                  from_dt, to_dt)
                # A/A parity: canonical vs instrumented EA over the same window.
                if longitudinal.get('status') == 'completed':
                    _run_aa_parity(run_dir, args, note, native, longitudinal)
                    longitudinal = _load_json(run_dir / 'longitudinal' / 'longitudinal.json',
                                              longitudinal)
                if longitudinal.get('status') == 'completed':
                    checkpoint('longitudinal')
                else:
                    mark_blocked('longitudinal')
        else:
            state['native_phases'] = 'BLOCKED'
            if _due('longitudinal'):
                longitudinal = {'status': 'BLOCKED', 'protocol': LONGITUDINAL_SPLIT,
                                'blocked': [{'phase': 'longitudinal',
                                             'status': 'BLOCKED',
                                             'reason': 'no MT5 terminal available; a genuine '
                                                       'uninterrupted continuous-capital backtest '
                                                       'requires the installed DEMO terminal'}],
                                'runs': {}, 'equity_file': None, 'trade_ledger': None}
                mark_blocked('longitudinal')
                note('[3/7] Longitudinal: BLOCKED (no MT5 terminal available; the '
                     'continuous-capital protocol is not approximated with reset monthly runs).')

        # --- Phase 4: forensics
        if _due('forensics'):
            forensics_out = phase_forensics(run_dir, note, longitudinal, native)
            if forensics_out.get('available'):
                checkpoint('forensics')
            else:
                mark_blocked('forensics')

        # --- Phase 5: robustness
        if _due('robustness'):
            robustness_out = phase_robustness(run_dir, note, longitudinal, forensics_out)
            if robustness_out.get('available'):
                checkpoint('robustness')
            else:
                mark_blocked('robustness')

        # --- Phase 6: capital protection
        if _due('capital'):
            capital_out = phase_capital_protection(run_dir, note, native)
            static_ok = capital_out['static_checks'].get('failclosed_gate_present', False)
            abstain = capital_out['native_checks'].get('abstention_reproduction', {})
            if static_ok and abstain.get('status') == 'PASS':
                checkpoint('capital')
            else:
                mark_blocked('capital')

        # --- Phase 7: gates & pack
        if _due('gates'):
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
        # Safe restoration of the previous terminal state.
        if closed_for_test and was_running and terminal is not None and not auto_started:
            try:
                reopen_terminal(terminal)
                note('Existing DEMO terminal reopened after the research runs.')
            except Exception as exc:
                state['errors'].append(f'Could not reopen DEMO terminal: {exc}')
                note('WARNING: DEMO terminal could not reopen.')
        if data is not None:
            capture_filtered_logs(data, run_dir, started)
        state['elapsed_seconds'] = round(time.time() - started, 1)
        state['phase_status'] = {'completed': sorted(completed),
                                 'blocked': sorted(blocked),
                                 'native_attempted': native_phases_attempted}
        _write_json(run_dir / 'manifest.json', state)
        (run_dir / 'READ_ME_FIRST.txt').write_text(
            'TRADER - one-click Quantitative Strategy Reliability & Robustness research\n'
            f'CANDIDATE APPROVAL VERDICT: {state["verdict"]}\n'
            'LIVE trading remains LOCKED. Vendor EA and presets unchanged.\n'
            'All runs are Strategy Tester historical research. They are NOT\n'
            'prospective DEMO performance; the DEMO stage stays separately authorized.\n'
            'Missing evidence is reported BLOCKED, never fabricated.\n'
            'Account passwords and private tester launch configuration (.ini) are\n'
            'excluded from this ZIP. MT5 HTML reports may contain an account\n'
            'identifier; handle the ZIP privately.\n', encoding='utf-8')
        if not zip_path.exists():
            try:
                _atomic_pack(run_dir, zip_path)
                note('EVIDENCE ZIP READY (upload this ONE ZIP):')
                note(str(zip_path))
            except Exception as exc:
                zip_packaging_failed = True
                note(f'ZIP PACKAGING FAILED: {exc}; raw evidence at {run_dir}')
    if zip_packaging_failed:
        return 3
    return 0 if state['verdict'] in ('PASS', 'FAIL') else 2


def _run_aa_parity(run_dir: Path, args, note, native: dict, longitudinal: dict) -> None:
    """Run the A/A parity pair: canonical vs instrumented EA, same window.

    Both passes use the frozen ER015 preset (identical inputs); the deal
    ledgers must match exactly before instrumented forensics are trusted.
    """
    from_dt, to_dt = native['from_dt'], native['to_dt']
    runs_dir = run_dir / 'runs'
    ctrl_def = {'key': 'aa_control',
                'label': 'A/A parity control (canonical EA, ER015 preset)',
                'expert': CORRECTED_EXPERT, 'preset': DIAGNOSTIC_PRESET,
                'deposit': HEALTHY_DEPOSIT}
    diag_def = {'key': 'forensics_diagnostic',
                'label': 'A/A parity diagnostic (instrumented EA, ER015 preset)',
                'expert': DIAGNOSTIC_EXPERT, 'preset': DIAGNOSTIC_PRESET,
                'deposit': HEALTHY_DEPOSIT}
    note('  A/A parity: running canonical control + instrumented diagnostic over '
         'the same window...')
    # Archive any previous diagnostic CSVs so the instrumented EA will write fresh.
    try:
        archive_previous_csvs(common_files(), run_dir)
    except GuardFailure:
        pass
    ctrl, ctrl_status = _run_native_pass(native, run_dir, args, ctrl_def,
                                         from_dt, to_dt, args.longitudinal_minutes,
                                         note, 'aa_control')
    diag_start = time.time()
    diag, diag_status = _run_native_pass(native, run_dir, args, diag_def,
                                         from_dt, to_dt, args.longitudinal_minutes,
                                         note, 'forensics_diagnostic')
    # Capture the instrumented diagnostic CSV (written to the common files).
    diag_out = runs_dir / 'forensics_diagnostic'
    diag_out.mkdir(parents=True, exist_ok=True)
    try:
        copy_fresh_csvs(common_files(), diag_out, diag_start)
    except GuardFailure as exc:
        note(f'  instrumented CSV not captured: {exc}')
    runs = longitudinal.setdefault('runs', {})
    if ctrl_status == 'ok' and ctrl is not None:
        runs['aa_control'] = {'metrics': ctrl['metrics'],
                              'report_path': ctrl['report_path']}
    if diag_status == 'ok' and diag is not None:
        runs['diagnostic'] = {'metrics': diag['metrics'],
                              'report_path': diag['report_path']}
    _write_json(run_dir / 'longitudinal' / 'longitudinal.json', longitudinal)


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
                        help='Per-run wall-clock limit for short native runs; default 180')
    parser.add_argument('--longitudinal-minutes', type=int, default=1440,
                        help='Wall-clock limit for the single continuous longitudinal '
                             'and A/A parity passes; default 1440 (24h, bounded)')
    parser.add_argument('--stamp', default='',
                        help='Run directory stamp (default: now)')
    parser.add_argument('--resume', action='store_true',
                        help='Resume from the last checkpoint (restored outputs, '
                             'retry BLOCKED phases)')
    parser.add_argument('--no-retry-blocked', action='store_true',
                        help='With --resume, do not retry previously BLOCKED phases')
    args = parser.parse_args()
    if args.max_minutes < 5 or args.max_minutes > 1440:
        parser.error('--max-minutes must be between 5 and 1440')
    if args.longitudinal_minutes < 5 or args.longitudinal_minutes > 10080:
        parser.error('--longitudinal-minutes must be between 5 and 10080')
    now = dt.datetime.now()
    args.from_date = args.from_date or (now - dt.timedelta(days=365 * 3)).strftime('%Y.%m.%d')
    args.to_date = args.to_date or now.strftime('%Y.%m.%d')
    args.stamp = args.stamp or ''
    return run(args)


if __name__ == '__main__':
    raise SystemExit(main())
