#!/usr/bin/env python3
"""TRADER - ONE-CLICK automated Strategy Tester validation (tester-only, historical).

Entry point: RUN_TESTER.bat. The owner runs one BAT file, the workflow completes,
and one ZIP (TRADER_VALIDATION_RESULTS.zip) is produced and its folder opened.

What it reuses (no new platform, no strategy changes):
  - tools/auto_nyao_stop_recovery.py: the validated guard/launch/verify/compare/pack
    pattern (single-MT5 detection, safe preflight, DEMO verification via the
    MetaTrader5 Python API, guarded tester-only control compile, deal-ledger A/A
    comparison, credential-safe ZIP packing).
  - tools/backtest/nyao_backtest.py: the proven Strategy Tester engine (tester INI,
    /config launch, fresh-report detection, equity log capture, report parsing).
  - tools/install_risk_safety.ps1: the validated fail-closed installer that compiles
    the corrected EA and writes a compilation receipt.

Root cause of the previous /config hang (from the repo's own diagnostic evidence:
RUN_TESTER.bat stub + tools/diagnose_mt5.ps1): the old auto-launch started the
terminal with a tester config while the DEMO session was not yet connected and
synchronized, so the tester began before trade-server synchronization and symbol
selection completed ("not synchronized with trade server", "cannot select symbol
in Market Watch"). The reliable sequence implemented here:
  1. detect exactly ONE installed MT5 (fail closed on ambiguity or a foreign
     terminal process - never a second launch, never touching other terminals);
  2. safe preflight launch with chart EAs DISABLED (Enabled=0 / AllowLiveTrading=0);
  3. verify connectivity, DEMO account mode, flat account and broker via the
     MetaTrader5 API, with bounded retries for "not ready" only;
  4. resolve XAUUSD by exact name AND contract spec (digits/point/min lot/stops
     level); different broker specs are NEVER treated as equivalent (BLOCKED);
  5. verify M5 history covers the requested window (BLOCKED when insufficient);
  6. close the terminal gracefully, then run each tester pass via /config with
     ShutdownTerminal=1, per-run timeout, one bounded retry, and fresh-report
     verification (a missing/stale report is BLOCKED, never accepted);
  7. reopen the terminal only if it was running before and we did not start it.

Every test gets a PASS / FAIL / BLOCKED verdict. Nothing is fabricated: a run
that cannot genuinely execute is BLOCKED with its evidence in the ZIP. Live
trading is never enabled; no broker orders are sent; no EA is attached to a
trading chart. Historical backtest results are NOT prospective DEMO performance.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import sys
import time
import traceback
from pathlib import Path

_TOOLS = Path(__file__).resolve().parent
if str(_TOOLS) not in sys.path:
    sys.path.insert(0, str(_TOOLS))

import auto_nyao_stop_recovery as sr  # validated guard/launch/verify/compare/pack
from backtest.nyao_backtest import (EQUITY_LOG, clear_report, common_files,
                                   equity_svg, parse_report, plain_number,
                                   read_equity, save_equity, set_tester_tab_graph)
from auto_nyao_stop_recovery import (BELOW_NORMAL_PRIORITY_CLASS, CONTROL_EXPERT,
                                    REQUIRED_ORIGINAL_SHA, GuardFailure,
                                    capture_filtered_logs, close_terminal,
                                    compile_tester_control, find_mt5,
                                    launch_safe_preflight, pack_evidence,
                                    reopen_terminal, sha256, verify_demo_after_autostart)

ROOT = Path(__file__).resolve().parents[1]
OUTPUT_ROOT = ROOT / 'local_runs' / 'validation'
ZIP_NAME = 'TRADER_VALIDATION_RESULTS.zip'
VENDOR = ROOT / 'nyao_scalper.mq5'
CORRECTED_SRC = ROOT / 'research' / 'risk_safety' / 'nyao_scalper_failclosed.mq5'
CORRECTED_EXPERT = r'TraderResearch\nyao_scalper_failclosed'
CORRECTED_EX5 = 'TraderResearch\\nyao_scalper_failclosed.ex5'
PERIOD = 'M5'
MODEL = '4'                                          # every tick based on real ticks
LEVERAGE = '1:100'
CURRENCY = 'USD'
HEALTHY_DEPOSIT = 3000.0                             # established protocol deposit
ABSTAIN_DEPOSIT = 100.0                              # below the ~$400 floor: must abstain
CONSERVATIVE_ABSTAIN_DEPOSIT = 500.0                 # $400-$1000: 2% cap must abstain
REPORT_NAME_RE = re.compile(r'TRADER_VAL_[A-Za-z0-9_]+')
SYMBOL_NAME_RE = re.compile(r'(?i)^XAUUSD@?$')

# Historical-data sync: official copy_rates_range, UTC-aware, bounded retries.
MIN_HISTORY_BARS = 100
HISTORY_TOLERANCE_S = 300          # 5-minute slack when comparing bar coverage
HISTORY_MAX_ATTEMPTS = 3

PRESETS = {
    'default': ROOT / 'settings' / 'xauusd-default.set',
    'conservative': ROOT / 'settings' / 'xauusd-conservative.set',
    'er00': ROOT / 'research' / 'entry_quality' / 'Trader_ENTRY_GATE_FIXED001.set',
    'er015': ROOT / 'research' / 'fresh_entry' / 'Trader_FRESH_ER015_FIXED001.set',
}
PRESET_INSTALL_NAMES = {
    'default': 'Trader_VAL_DEFAULT.set',
    'conservative': 'Trader_VAL_CONSERVATIVE.set',
    'er00': 'Trader_VAL_ER00.set',
    'er015': 'Trader_VAL_ER015.set',
}


# --------------------------------------------------------------------------- helpers

def report_inputs(path):
    """The tester report's frozen input fields, as <b>key=value</b> pairs."""
    return dict(re.findall(r'(?is)<b>\s*([A-Za-z_]\w*)=([^<\r\n]+)</b>', sr.read_text_any(path)))


def default_window(now=None):
    """Three complete months ending with the month before the current one."""
    now = now or dt.datetime.now()
    first_of_this = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    y, m = first_of_this.year, first_of_this.month
    y2, m2 = (y - 1, m + 9) if m <= 3 else (y, m - 3)
    return dt.datetime(y2, m2, 1), first_of_this


def parse_date(text):
    return dt.datetime.strptime(text, '%Y.%m.%d')


def as_utc(d):
    """Naive datetime -> UTC-aware. The MetaTrader5 API requires UTC datetimes."""
    return d if d.tzinfo is not None else d.replace(tzinfo=dt.timezone.utc)


def make_tester_ini(login, server, report_name, expert, preset, symbol,
                    deposit, from_date, to_date):
    """Tester-only /config INI. Chart EAs stay disabled; the terminal shuts down
    itself when the pass finishes (ShutdownTerminal=1)."""
    if not isinstance(login, int) or login <= 0:
        raise GuardFailure('Cannot lock tester to a validated DEMO login')
    if not server or re.search(r'[\r\n=\[\]]', server):
        raise GuardFailure('Invalid DEMO server name')
    if not REPORT_NAME_RE.fullmatch(report_name):
        raise GuardFailure('Unsafe report name')
    if not expert or not preset or not symbol:
        raise GuardFailure('Tester expert, preset or symbol missing')
    return '\n'.join([
        '[Common]', f'Login={login}', f'Server={server}',
        '[Experts]', 'Enabled=0', 'AllowLiveTrading=0', 'AllowDllImport=0',
        'Account=1', 'Profile=1',
        '[Tester]', f'Expert={expert}', f'ExpertParameters={preset}',
        f'Symbol={symbol}', f'Period={PERIOD}', f'Model={MODEL}',
        'ExecutionMode=0', 'Optimization=0', 'ForwardMode=0',
        f'FromDate={from_date:%Y.%m.%d}', f'ToDate={to_date:%Y.%m.%d}',
        f'Deposit={plain_number(deposit)}', f'Currency={CURRENCY}', f'Leverage={LEVERAGE}',
        'Visual=0', 'UseLocal=1', 'UseRemote=0', 'UseCloud=0',
        f'Report={report_name}', 'ReplaceReport=1', 'ShutdownTerminal=1', '',
    ])


def install_preset(data, src, install_name):
    """Byte-exact install of a repo SET file into the tester profiles; hash-pinned."""
    dest = data / 'MQL5' / 'Profiles' / 'Tester' / install_name
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest)
    if sha256(dest) != sha256(src):
        raise GuardFailure(f'Installed preset {install_name} differs from repository source')
    return dest


def run_risk_safety_installer(terminal, data, run_dir, started):
    """Reuse the validated fail-closed installer to compile the corrected EA."""
    res = subprocess.run(
        ['powershell.exe', '-NoLogo', '-NoProfile', '-NonInteractive',
         '-ExecutionPolicy', 'Bypass', '-File',
         str(ROOT / 'tools' / 'install_risk_safety.ps1'),
         '-TerminalPath', str(terminal), '-DataFolder', str(data)],
        capture_output=True, text=True, timeout=600)
    (run_dir / 'compile' / 'risk_safety_install.log').write_text(
        (res.stdout or '') + '\n' + (res.stderr or ''), encoding='utf-8')
    if res.returncode != 0 or 'SUCCESS' not in (res.stdout or ''):
        raise GuardFailure('Risk-safety installer FAILED (compile/verification); '
                           'see compile/risk_safety_install.log')
    # Capture the installer's own receipt + compile log (fresh this run only).
    folder = ROOT / 'local_runs' / 'risk_safety'
    candidates = sorted((p for p in folder.iterdir() if p.is_dir()),
                        key=lambda p: p.stat().st_mtime, reverse=True) if folder.is_dir() else []
    for c in candidates:
        receipt, log = c / 'receipt.json', c / 'compile.log'
        if (receipt.is_file() or log.is_file()) and max(
                [p.stat().st_mtime for p in (receipt, log) if p.is_file()]) >= started - 120:
            for src_file in (receipt, log):
                if src_file.is_file():
                    shutil.copy2(src_file, run_dir / 'compile' / src_file.name)
            break
    ex5 = data / 'MQL5' / 'Experts' / 'TraderResearch' / 'nyao_scalper_failclosed.ex5'
    if not ex5.is_file() or ex5.stat().st_size < 512:
        raise GuardFailure('Corrected EX5 missing or empty after the validated installer')
    return ex5


def resolve_xau_symbol(terminal, from_dt, to_dt):
    """Resolve XAUUSD by exact name AND contract spec; never equate different specs.

    Returns (symbol, candidates, history_bars, environment). Raises GuardFailure
    (BLOCKED) when the symbol is missing, specs are ambiguous, or history is short.
    """
    try:
        import MetaTrader5 as mt5
    except ImportError as exc:
        raise GuardFailure('MetaTrader5 Python package missing. Run: '
                           'py -3 -m pip install MetaTrader5') from exc
    if not mt5.initialize(path=str(terminal), timeout=30000):
        raise GuardFailure('Could not initialize the MetaTrader5 API for symbol resolution')
    try:
        symbols = mt5.symbols_get()
        if not symbols:
            raise GuardFailure('Terminal reports no symbols - not connected to a DEMO server')
        candidates = []
        for s in symbols:
            name = str(getattr(s, 'name', '') or '').strip()
            if not SYMBOL_NAME_RE.fullmatch(name):
                continue
            info = mt5.symbol_info(name)
            if info is None:
                continue
            candidates.append({
                'name': name,
                'digits': int(getattr(info, 'digits', -1)),
                'point': str(getattr(info, 'point', '')),
                'min_lot': float(getattr(info, 'min_lot', -1.0)),
                'volume_min': float(getattr(info, 'volume_min', -1.0)),
                'trade_stops_level': int(getattr(info, 'trade_stops_level', -1)),
                'enabled': bool(getattr(info, 'enabled', False)),
                'visible': bool(getattr(info, 'visible', False)),
            })
        if not candidates:
            raise GuardFailure('XAUUSD is not available on this DEMO server '
                               '(no XAUUSD variant in Market Watch)')
        groups = {}
        for c in candidates:
            sig = (c['digits'], c['point'], c['min_lot'], c['volume_min'],
                   c['trade_stops_level'])
            groups.setdefault(sig, []).append(c['name'])
        if len(groups) > 1:
            raise GuardFailure(
                'AMBIGUOUS XAUUSD SPECS: %d distinct broker contract specifications found; '
                'refusing to treat different specs as equivalent. Full evidence in '
                'environment/symbol_specs.json' % len(groups))
        names = sorted(groups[next(iter(groups))])
        symbol = 'XAUUSD' if 'XAUUSD' in names else names[0]
        # Historical data via the OFFICIAL copy_rates_range API with UTC-aware
        # datetimes. Bounded retries, explicit None/empty/short handling and
        # last_error() diagnostics; the returned data must be well-formed and
        # must actually cover the requested window.
        from_utc, to_utc = as_utc(from_dt), as_utc(to_dt)
        from_ts, to_ts = from_utc.timestamp(), to_utc.timestamp()
        attempts = []
        bars = None
        for attempt in range(1, HISTORY_MAX_ATTEMPTS + 1):
            # The official API returns an array of (time, open, high, low,
            # close, tick_volume, spread, real_volume) tuples, or None on
            # error. Index-based access only: tuples/numpy rows have no .time.
            bars = mt5.copy_rates_range(symbol, mt5.TIMEFRAME_M5, from_utc, to_utc)
            err = mt5.last_error()
            attempts.append({'attempt': attempt,
                             'bars': 0 if bars is None else len(bars),
                             'last_error': [err[0], str(err[1])] if err else None})
            if bars is not None and len(bars) > 0:
                break
            if attempt < HISTORY_MAX_ATTEMPTS:
                time.sleep(2)
        if bars is None or len(bars) == 0:
            err = mt5.last_error()
            raise GuardFailure('XAUUSD M5 history unavailable after %d attempts; '
                               'last_error=%s; attempts=%s'
                               % (HISTORY_MAX_ATTEMPTS,
                                  [err[0], str(err[1])] if err else None, attempts))
        history = len(bars)
        if history < MIN_HISTORY_BARS:
            raise GuardFailure(f'XAUUSD history insufficient for the requested window: '
                               f'{history} M5 bars (need {MIN_HISTORY_BARS}); attempts={attempts}')
        first_t, last_t = int(bars[0][0]), int(bars[-1][0])
        covered = (first_t <= from_ts + HISTORY_TOLERANCE_S and
                   last_t >= to_ts - HISTORY_TOLERANCE_S)
        if not covered:
            raise GuardFailure(
                'XAUUSD history does not cover the requested window: '
                f'first bar {dt.datetime.fromtimestamp(first_t, dt.timezone.utc):%Y.%m.%d %H:%M} UTC, '
                f'last bar {dt.datetime.fromtimestamp(last_t, dt.timezone.utc):%Y.%m.%d %H:%M} UTC, '
                f'window {from_utc:%Y.%m.%d %H:%M} - {to_utc:%Y.%m.%d %H:%M} UTC; attempts={attempts}')
        acct = mt5.account_info()
        env = {
            'server': str(getattr(acct, 'server', '') or ''),
            'trade_mode': int(getattr(acct, 'trade_mode', -1)),
            'currency': str(getattr(acct, 'currency', '') or ''),
            'leverage': int(getattr(acct, 'leverage', 0) or 0),
            'balance': float(getattr(acct, 'balance', 0.0) or 0.0),
            'equity': float(getattr(acct, 'equity', 0.0) or 0.0),
            'history_bars_m5': history,
            'history_first_bar_utc': f'{dt.datetime.fromtimestamp(first_t, dt.timezone.utc):%Y.%m.%d %H:%M}',
            'history_last_bar_utc': f'{dt.datetime.fromtimestamp(last_t, dt.timezone.utc):%Y.%m.%d %H:%M}',
            'history_window_utc': [f'{from_utc:%Y.%m.%d %H:%M}', f'{to_utc:%Y.%m.%d %H:%M}'],
            'history_attempts': attempts,
        }
        return symbol, candidates, history, env
    finally:
        mt5.shutdown()


# --------------------------------------------------------------------------- tester runs

def build_matrix(symbol):
    """The required validation runs. Comparisons keep identical conditions on
    both sides; only the documented single variable changes."""
    return [
        {'key': 'parity_original', 'label': 'Original control, default profile',
         'expert': CONTROL_EXPERT, 'preset': 'default', 'deposit': HEALTHY_DEPOSIT,
         'expect': 'trades'},
        {'key': 'parity_corrected', 'label': 'Corrected fail-closed, default profile',
         'expert': CORRECTED_EXPERT, 'preset': 'default', 'deposit': HEALTHY_DEPOSIT,
         'expect': 'trades'},
        {'key': 'risk_abstain_default', 'label': 'Corrected, tiny deposit (must abstain)',
         'expert': CORRECTED_EXPERT, 'preset': 'default', 'deposit': ABSTAIN_DEPOSIT,
         'expect': 'no_trades'},
        {'key': 'risk_abstain_conservative',
         'label': 'Corrected conservative, small deposit (must abstain)',
         'expert': CORRECTED_EXPERT, 'preset': 'conservative',
         'deposit': CONSERVATIVE_ABSTAIN_DEPOSIT, 'expect': 'no_trades'},
        {'key': 'defect_original_small',
         'label': 'Original control, tiny deposit (fail-open defect evidence)',
         'expert': CONTROL_EXPERT, 'preset': 'default', 'deposit': ABSTAIN_DEPOSIT,
         'expect': 'trades'},
        {'key': 'er00', 'label': 'ER0.00 fixed-lot',
         'expert': CORRECTED_EXPERT, 'preset': 'er00', 'deposit': HEALTHY_DEPOSIT,
         'expect': 'trades'},
        {'key': 'er015', 'label': 'ER0.15 fixed-lot',
         'expert': CORRECTED_EXPERT, 'preset': 'er015', 'deposit': HEALTHY_DEPOSIT,
         'expect': 'trades'},
        {'key': 'prof_conservative', 'label': 'Conservative profile',
         'expert': CORRECTED_EXPERT, 'preset': 'conservative',
         'deposit': HEALTHY_DEPOSIT, 'expect': 'trades'},
    ]


def run_tester_pass(terminal, ini, minutes, progress):
    """One unattended /config tester pass; the terminal shuts itself down.
    Returns (start_epoch, status) with status done/timeout."""
    start = time.time()
    proc = subprocess.Popen(f'"{terminal}" /config:"{ini}"',
                            creationflags=BELOW_NORMAL_PRIORITY_CLASS)
    deadline = time.monotonic() + minutes * 60
    status = 'done'
    try:
        while proc.poll() is None:
            if time.monotonic() >= deadline:
                proc.kill()
                proc.wait(timeout=30)
                status = 'timeout'
                break
            time.sleep(3)
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait(timeout=30)
    return start, status


def execute_run(terminal, data, run, run_dir, stamp, args, symbol, login, server,
                from_date, to_date, attempt=1):
    """Run one matrix entry once. Returns (record, status) where status is
    ok / timeout / no_report. Never accepts a stale or missing report."""
    base = f'TRADER_VAL_{run["key"].upper()}_{stamp}' + (f'_R{attempt}' if attempt > 1 else '')
    ini = run_dir / f'private_{base}.ini'
    sr.write_utf16(ini, make_tester_ini(login, server, base, run['expert'],
                                        PRESET_INSTALL_NAMES[run['preset']], symbol,
                                        run['deposit'], from_date, to_date))
    clear_report(data, base)
    (common_files() / EQUITY_LOG).unlink(missing_ok=True)
    set_tester_tab_graph(data)
    start, status = run_tester_pass(terminal, ini, args.max_minutes, run['label'])
    htm = data / f'{base}.htm'
    fresh = status == 'done' and htm.is_file() and htm.stat().st_mtime >= start - 3
    if not fresh:
        return None, status if status == 'timeout' else 'no_report'
    out = run_dir / 'runs' / run['key']
    out.mkdir(parents=True, exist_ok=True)
    report_dst = sr.copy_report(data, terminal, base, out, start)
    raw = common_files() / EQUITY_LOG
    if raw.is_file():
        shutil.copy2(raw, out / 'nyao_equity_raw.csv')
        if save_equity(raw, out / 'equity.csv'):
            rows = read_equity(out / 'equity.csv')
            if rows:
                (out / 'equity.svg').write_text(equity_svg(rows), encoding='utf-8')
    metrics = parse_report(htm)
    if metrics is None:
        return None, 'no_report'
    (out / 'metrics.json').write_text(json.dumps(metrics, indent=2), encoding='utf-8')
    (out / 'params.json').write_text(json.dumps(report_inputs(htm), indent=2),
                                     encoding='utf-8')
    record = dict(run)
    record.update({'report': base, 'report_path': str(report_dst),
                   'metrics': metrics, 'inputs': report_inputs(htm)})
    return record, 'ok'


# --------------------------------------------------------------------------- comparisons

def compare_inputs(a, b, ignore):
    """(equal_except, diff) for two report input dicts, ignoring `ignore` keys."""
    diff = {k: (a.get(k), b.get(k)) for k in set(a) | set(b)
            if k not in ignore and a.get(k) != b.get(k)}
    return (not diff), diff


def verdict_for_run(run, record):
    if record is None:
        return 'BLOCKED', 'run did not produce a fresh report'
    m = record['metrics']
    if run['expect'] == 'no_trades':
        if m['trades'] == 0:
            return 'PASS', f'abstained as required (0 trades, net {m["net"]:.2f})'
        return 'FAIL', f'traded despite the risk budget ({m["trades"]} trades)'
    if m['trades'] > 0:
        return 'PASS', f'{m["trades"]} trades, net {m["net"]:.2f}'
    return 'FAIL', 'no trades on a healthy symbol with valid metadata'


# --------------------------------------------------------------------------- main flow

def run(args):
    stamp = dt.datetime.now().strftime('%Y%m%d_%H%M%S_%f')[:-3]
    run_dir = OUTPUT_ROOT / stamp
    run_dir.mkdir(parents=True, exist_ok=False)
    (run_dir / 'compile').mkdir(parents=True, exist_ok=True)
    zip_path = ROOT / ZIP_NAME
    started = time.time()
    state = {
        'verdict': 'FAILED_CLOSED__HISTORICAL_RESEARCH_ONLY__LIVE_LOCKED',
        'date': stamp,
        'task': 'one-click automated Strategy Tester validation (tester-only, historical)',
        'live_trading_permitted': False,
        'optimization': False,
        'period': PERIOD,
        'model': f'{MODEL} (every tick based on real ticks)',
        'leverage': LEVERAGE,
        'currency': CURRENCY,
        'window': [args.from_date, args.to_date],
        'errors': [],
        'tests': {},
    }
    log = run_dir / 'runner.log'
    log.write_text('', encoding='utf-8')

    def note(message):
        msg = str(message)
        print(msg, flush=True)
        with log.open('a', encoding='utf-8') as f:
            f.write(msg + '\n')

    terminal = data = None
    was_running = auto_started = closed_for_test = False
    zip_packaging_failed = False
    results = {}
    try:
        if sha256(VENDOR) not in REQUIRED_ORIGINAL_SHA:
            raise GuardFailure('Original vendor EA checksum drifted; no run permitted')
        note('[1/8] Detecting the installed MT5 terminal, MetaEditor and data folder...')
        terminal, data = find_mt5(args.data_folder)
        state['terminal'] = str(terminal)
        state['data_folder'] = str(data)
        note(f'PASS: one unambiguous MT5 installation found ({terminal.parent.name}).')

        note('[2/8] Safe preflight launch (chart EAs disabled) and DEMO verification...')
        auto_started = launch_safe_preflight(terminal, run_dir)
        login, server = verify_demo_after_autostart(terminal, data, auto_started)
        was_running = True
        state['safe_preflight_autostart'] = auto_started
        state['demo_verified'] = True
        state['demo_server'] = server
        note('PASS: DEMO account verified (connectivity, account mode, flat account); '
             'login ID omitted from all output.')

        note('[3/8] Resolving XAUUSD symbol, contract specs and M5 history...')
        from_dt, to_dt = parse_date(args.from_date), parse_date(args.to_date)
        symbol, candidates, history, env = resolve_xau_symbol(terminal, from_dt, to_dt)
        state['symbol'] = symbol
        state['symbol_candidates'] = candidates
        state['environment'] = env
        (run_dir / 'environment').mkdir(exist_ok=True)
        (run_dir / 'environment' / 'symbol_specs.json').write_text(
            json.dumps({'selected': symbol, 'candidates': candidates,
                        'environment': env}, indent=2), encoding='utf-8')
        note(f'PASS: XAUUSD resolved as {symbol} ({history} M5 bars, '
             f'{len(candidates)} spec-identical candidate(s)).')

        note('[4/8] Installing the exact existing SET files (hash-pinned)...')
        for key, src in PRESETS.items():
            if not src.is_file():
                raise GuardFailure(f'Required preset missing: {src}')
            install_preset(data, src, PRESET_INSTALL_NAMES[key])
        state['presets'] = {k: sha256(v) for k, v in PRESETS.items()}
        note(f'PASS: {len(PRESETS)} presets installed byte-exact and hash-pinned.')

        note('[5/8] Compiling the corrected EA via the validated risk-safety installer...')
        corrected_ex5 = run_risk_safety_installer(terminal, data, run_dir, started)
        state['fingerprints'] = {
            'vendor_mq5': sha256(VENDOR),
            'corrected_mq5': sha256(CORRECTED_SRC),
            'corrected_ex5': sha256(corrected_ex5),
        }
        note('PASS: corrected EA compiled; installer receipt and log captured.')

        note('[6/8] Compiling the original EA as a tester-only guarded control...')
        control_ex5 = compile_tester_control(terminal, data, VENDOR, run_dir)
        state['fingerprints']['control_ex5'] = sha256(control_ex5)
        state['fingerprints']['control_mq5'] = sha256(
            data / 'MQL5' / 'Experts' / 'TraderResearch' / 'nyao_scalper_control.mq5')
        note('PASS: original EA compiled tester-only (cannot run on a chart).')

        note('[7/8] Running the validation matrix (tester-only, /config, ShutdownTerminal)...')
        if not close_terminal(terminal, wait_s=120):
            raise GuardFailure('Running DEMO MT5 could not close gracefully; no forced shutdown')
        closed_for_test = True
        for i, run in enumerate(build_matrix(symbol), 1):
            record, status = execute_run(terminal, data, run, run_dir, stamp, args,
                                         symbol, login, server, from_dt, to_dt)
            if status != 'ok' and status in ('timeout', 'no_report'):
                note(f'  {run["key"]}: {status} - one bounded retry...')
                record, status = execute_run(terminal, data, run, run_dir, stamp, args,
                                             symbol, login, server, from_dt, to_dt, attempt=2)
            verdict, detail = verdict_for_run(run, record)
            state['tests'][run['key']] = {'verdict': verdict, 'detail': detail,
                                          'label': run['label']}
            results[run['key']] = record
            note(f'  [{i}/8] {run["key"]}: {verdict} - {detail}')

        note('[8/8] Comparing results and writing the evidence package...')
        parity = compare_parity(results, state)
        er = compare_pair(results, 'er00', 'er015', state,
                          ignore=('MinEfficiencyToTrade',),
                          label='ER0.00 vs ER0.15 (identical fixed-lot inputs)')
        prof = compare_pair(results, 'parity_corrected', 'prof_conservative', state,
                            ignore=('MaxOpenOrders', 'MaxRiskPerTradePct'),
                            label='Default vs conservative profile (same strategy)')
        summarize(state, results, parity, er, prof)
    except (GuardFailure, OSError, subprocess.SubprocessError, ValueError,
            RuntimeError) as exc:
        state['errors'].append(f'{type(exc).__name__}: {exc}')
        note('FAIL CLOSED: ' + f'{type(exc).__name__}: {exc}')
    except Exception as exc:
        state['errors'].append(f'{type(exc).__name__}: {exc}')
        (run_dir / 'unexpected_error.txt').write_text(traceback.format_exc(),
                                                     encoding='utf-8')
        note(f'FAIL CLOSED: unexpected {type(exc).__name__}; details in ZIP.')
    finally:
        if closed_for_test and was_running and terminal is not None and not auto_started:
            try:
                reopen_terminal(terminal)
                note('Existing DEMO terminal reopened after the validation runs.')
            except Exception as exc:
                state['errors'].append(f'Could not reopen DEMO terminal: {exc}')
                note('WARNING: DEMO terminal could not reopen.')
        if data is not None:
            capture_filtered_logs(data, run_dir, started)
        state['elapsed_seconds'] = round(time.time() - started, 1)
        state['files_sha256'] = {
            p.relative_to(run_dir).as_posix(): sha256(p)
            for p in run_dir.rglob('*')
            if p.is_file() and p.name not in ('manifest.json', 'runner.log')
            and not p.name.lower().endswith('.ini')
        }
        (run_dir / 'manifest.json').write_text(
            json.dumps(state, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
        write_summary(run_dir, state, results)
        (run_dir / 'READ_ME_FIRST.txt').write_text(
            'TRADER - one-click automated Strategy Tester validation (historical)\n'
            f'VERDICT: {state["verdict"]}\n'
            'LIVE trading remains LOCKED. Vendor EA and presets unchanged.\n'
            'All runs are Strategy Tester historical research. They are NOT\n'
            'prospective DEMO performance; the DEMO stage stays separately authorized.\n'
            'Account passwords and private tester launch configuration (.ini) are\n'
            'excluded from this ZIP. MT5 HTML reports may contain an account\n'
            'identifier; handle the ZIP privately.\n', encoding='utf-8')
        try:
            pack_evidence(run_dir, zip_path)
            note('')
            note('EVIDENCE ZIP READY (upload this ONE ZIP):')
            note(str(zip_path))
            note('VERDICT: ' + state['verdict'])
            if os.name == 'nt':
                try:
                    os.startfile(str(ROOT))            # open the containing folder
                    note('The ZIP folder has been opened.')
                except OSError:
                    note('Could not auto-open the folder; see the path above.')
        except Exception as exc:
            zip_packaging_failed = True
            note(f'ZIP PACKAGING FAILED: {exc}; raw evidence at {run_dir}')
    if zip_packaging_failed:
        return 3
    return 0 if state['verdict'].startswith('COMPLETE') else 2


def compare_parity(results, state):
    a, b = results.get('parity_original'), results.get('parity_corrected')
    entry = {'label': 'Original vs corrected (identical default profile)'}
    if a is None or b is None:
        entry['verdict'] = 'BLOCKED'
        entry['detail'] = 'one side missing a fresh report'
    else:
        equal, diff = compare_inputs(a['inputs'], b['inputs'], ignore=())
        # deal-ledger parity needs the report paths on disk
        try:
            ledger = sr.compare_native_reports(report_path(results, 'parity_original'),
                                               report_path(results, 'parity_corrected'))
        except GuardFailure as exc:
            ledger = {'error': str(exc)}
        same_summary = (a['metrics']['trades'] == b['metrics']['trades'] and
                        abs(a['metrics']['net'] - b['metrics']['net']) <= 0.02)
        entry['inputs_identical'] = equal
        entry['input_diff'] = diff
        entry['deal_ledger_parity'] = ledger.get('exact_native_deal_parity') if ledger else None
        entry['same_trades_and_net'] = same_summary
        if not equal:
            entry['verdict'] = 'FAIL'
            entry['detail'] = 'tester inputs differ between the two EAs'
        elif ledger and ledger.get('exact_native_deal_parity') and same_summary:
            entry['verdict'] = 'PASS'
            entry['detail'] = ('identical deal ledger and summary under identical inputs '
                               f'({a["metrics"]["trades"]} trades, net {a["metrics"]["net"]:.2f})')
        else:
            entry['verdict'] = 'FAIL'
            entry['detail'] = ('diverged: ' + str(ledger or 'summary mismatch'))
    state['tests']['parity'] = entry
    return entry


def report_path(results, key):
    """Locate the copied report .htm for a completed run."""
    record = results.get(key)
    if not record:
        raise GuardFailure('missing run')
    return Path(record['report_path'])


def compare_pair(results, key_a, key_b, state, ignore, label):
    a, b = results.get(key_a), results.get(key_b)
    entry = {'label': label}
    if a is None or b is None:
        entry['verdict'] = 'BLOCKED'
        entry['detail'] = 'one side missing a fresh report'
    else:
        equal, diff = compare_inputs(a['inputs'], b['inputs'], ignore=set(ignore))
        entry['inputs_identical_except'] = sorted(ignore)
        entry['input_diff'] = diff
        entry['a'] = {'trades': a['metrics']['trades'], 'net': a['metrics']['net'],
                      'dd_pct': a['metrics']['dd_pct'], 'quality': a['metrics']['quality']}
        entry['b'] = {'trades': b['metrics']['trades'], 'net': b['metrics']['net'],
                      'dd_pct': b['metrics']['dd_pct'], 'quality': b['metrics']['quality']}
        if not equal:
            entry['verdict'] = 'FAIL'
            entry['detail'] = 'inputs differ beyond the documented variable'
        else:
            entry['verdict'] = 'PASS'
            entry['detail'] = ('both sides ran under identical conditions; metrics reported '
                               'as historical evidence (not a profitability claim)')
    state['tests'][f'{key_a}_vs_{key_b}'] = entry
    return entry


def summarize(state, results, parity, er, prof):
    tests = state['tests']
    # The fail-open defect demonstration is evidence about the ORIGINAL EA, not a
    # gate on the corrected EA: it never blocks the overall verdict.
    gates = {k: t for k, t in tests.items() if k != 'defect_original_small'}
    if any(t['verdict'] == 'FAIL' for t in gates.values()):
        state['verdict'] = 'FAILED_CLOSED__HISTORICAL_RESEARCH_ONLY__LIVE_LOCKED'
    elif any(t['verdict'] == 'BLOCKED' for t in tests.values()):
        state['verdict'] = 'PARTIAL__BLOCKED_ITEMS__HISTORICAL_RESEARCH_ONLY__LIVE_LOCKED'
    else:
        state['verdict'] = 'COMPLETE_HISTORICAL_VALIDATION__DEMO_SEPARATELY_AUTHORIZED'
    if parity['verdict'] == 'PASS':
        state['recommendation'] = (
            'Evidence supports the canonical candidate for the SEPARATELY AUTHORIZED '
            'prospective DEMO stage: gold default M5 with the fail-closed variant '
            '(conservative profile as the bounded-exposure option). Historical backtest '
            'results are not prospective DEMO performance; do not enable live trading.')
    elif parity['verdict'] == 'FAIL':
        state['recommendation'] = (
            'Do NOT proceed to a prospective DEMO: original-vs-corrected parity diverged. '
            'Investigate the divergence before any DEMO stage. Live trading remains locked.')
    else:
        state['recommendation'] = (
            'Validation incomplete: review the BLOCKED items in this ZIP. No DEMO '
            'recommendation until the validation completes. Live trading remains locked.')


def write_summary(run_dir, state, results):
    lines = ['# TRADER - One-click validation executive summary', '',
             f'**Verdict:** `{state["verdict"]}`', '',
             'Historical Strategy Tester research only. Live trading is LOCKED. These results '
             'are not prospective DEMO performance.', '',
             '## Environment', '',
             f'- Terminal: `{state.get("terminal", "n/a")}`',
             f'- Data folder: `{state.get("data_folder", "n/a")}`',
             f'- Symbol resolved: `{state.get("symbol", "n/a")}` '
             f'({state.get("environment", {}).get("history_bars_m5", "n/a")} M5 bars)',
             f'- DEMO server: `{state.get("demo_server", "n/a")}` (login omitted)',
             f'- Window: {state.get("window")} | {PERIOD} | model {MODEL} | '
             f'deposit/leverage varies per run (see runs)', '',
             '## Test verdicts', '',
             '| Test | Verdict | Detail |', '|---|---|---|']
    for key, t in state['tests'].items():
        lines.append(f'| {t.get("label", key)} | **{t["verdict"]}** | {t["detail"]} |')
    lines += ['', '## Comparisons', '',
              f'- Parity: **{state["tests"].get("parity", {}).get("verdict", "n/a")}** - '
              f'{state["tests"].get("parity", {}).get("detail", "")}',
              f'- ER0.00 vs ER0.15: **{state["tests"].get("er00_vs_er015", {}).get("verdict", "n/a")}**',
              f'- Default vs conservative: **{state["tests"].get("parity_corrected_vs_prof_conservative", {}).get("verdict", "n/a")}**',
              '', '## Recommendation', '', state.get('recommendation', 'n/a'), '']
    if state['errors']:
        lines += ['', '## Errors', ''] + [f'- {e}' for e in state['errors']]
    (run_dir / 'executive_summary.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    (run_dir / 'verdicts.json').write_text(
        json.dumps({'overall': state['verdict'], 'tests': state['tests'],
                    'recommendation': state.get('recommendation')},
                   indent=2, ensure_ascii=False) + '\n', encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--data-folder', default='',
                        help='Disambiguate multiple MT5 demo data folders')
    parser.add_argument('--from', dest='from_date', default='',
                        help='Window start, YYYY.MM.DD (default: 3 complete months back)')
    parser.add_argument('--to', dest='to_date', default='',
                        help='Window end, YYYY.MM.DD (default: first day of this month)')
    parser.add_argument('--max-minutes', type=int, default=180,
                        help='Per-run wall-clock limit; default 180')
    args = parser.parse_args()
    if args.max_minutes < 5 or args.max_minutes > 1440:
        parser.error('--max-minutes must be between 5 and 1440')
    from_dt, to_dt = default_window()
    args.from_date = args.from_date or from_dt.strftime('%Y.%m.%d')
    args.to_date = args.to_date or to_dt.strftime('%Y.%m.%d')
    parse_date(args.from_date)
    parse_date(args.to_date)
    if parse_date(args.from_date) >= parse_date(args.to_date):
        parser.error('--from must be before --to')
    return run(args)


if __name__ == '__main__':
    raise SystemExit(main())
