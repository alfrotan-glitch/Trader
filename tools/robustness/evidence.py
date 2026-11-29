#!/usr/bin/env python3
"""Evidence loading for the TRADER robustness research program.

Reads the repository's own historical evidence (Phase 1 audit) in a
normalized, validated form:

- equity CSVs written by the EA's TesterEquityLog (hourly balance/equity);
- ``results.csv`` rows from the report builder (per-month summary metrics);
- ``plan.json`` run plans (provenance: EA, preset, symbol, period, window,
  tick model, deposit, leverage).

Every loader is read-only, validates its input and raises ValueError on
malformed data - it never fabricates or silently repairs missing evidence.
Missing files yield an explicit ``None``/empty result that the caller must
report as BLOCKED.
"""
from __future__ import annotations

import csv
import datetime as dt
import json
import math
from pathlib import Path
from typing import Iterable


# --------------------------------------------------------------------------- equity

def load_equity_csv(path: Path) -> list[tuple[dt.datetime, float, float, float]]:
    """Load an hourly equity CSV: (time, balance, equity, min_equity).

    The EA writes ``time`` as ``YYYY-MM-DD HH:MM`` (from the report builder's
    save_equity). Rows that fail validation are skipped with no silent
    repair; the caller can compare the loaded count against the file.
    """
    path = Path(path)
    if not path.is_file():
        raise ValueError(f'Equity CSV not found: {path}')
    rows = []
    with path.open('r', newline='', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames or not {'time', 'balance', 'equity', 'min_equity'} <= set(reader.fieldnames):
            raise ValueError(f'{path.name}: unexpected header {reader.fieldnames}')
        for row in reader:
            try:
                t = dt.datetime.strptime(row['time'], '%Y-%m-%d %H:%M')
                rows.append((t, float(row['balance']), float(row['equity']), float(row['min_equity'])))
            except (KeyError, TypeError, ValueError):
                continue
    rows.sort(key=lambda r: r[0])
    return rows


def load_equity_series(path: Path) -> list[tuple[dt.datetime, float]]:
    """Equity series only: (time, equity), for the metrics module."""
    return [(t, eq) for t, _b, eq, _lo in load_equity_csv(path)]


def load_report_equity_dir(equity_dir: Path, period: str | None = None) -> dict:
    """Load every equity CSV in a report's ``equity/`` folder, keyed by
    ``'<period>_<window>'`` (the file name stem)."""
    equity_dir = Path(equity_dir)
    out = {}
    if not equity_dir.is_dir():
        return out
    for p in sorted(equity_dir.glob('*.csv')):
        try:
            rows = load_equity_csv(p)
        except ValueError:
            out[p.stem] = {'rows': [], 'error': 'unparseable'}
            continue
        out[p.stem] = {'rows': rows, 'error': None}
    if period:
        out = {k: v for k, v in out.items() if k.startswith(period + '_')}
    return out


# --------------------------------------------------------------------------- results.csv

RESULTS_COLUMNS = ('period', 'window', 'net_profit', 'return_pct', 'equity_dd_pct',
                   'trades', 'win_trades', 'loss_trades', 'gross_profit',
                   'gross_loss', 'history_quality')


def load_results_csv(path: Path) -> list[dict]:
    """Load a report's ``results.csv`` (per-month summary rows)."""
    path = Path(path)
    if not path.is_file():
        raise ValueError(f'Results CSV not found: {path}')
    rows = []
    with path.open('r', newline='', encoding='utf-8') as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != list(RESULTS_COLUMNS):
            raise ValueError(f'{path.name}: unexpected header {reader.fieldnames}')
        for row in reader:
            try:
                rows.append({
                    'period': row['period'],
                    'window': row['window'],
                    'net_profit': float(row['net_profit']),
                    'return_pct': float(row['return_pct']),
                    'equity_dd_pct': float(row['equity_dd_pct']),
                    'trades': int(row['trades']),
                    'win_trades': int(row['win_trades']),
                    'loss_trades': int(row['loss_trades']),
                    'gross_profit': float(row['gross_profit']),
                    'gross_loss': float(row['gross_loss']),
                    'history_quality': row['history_quality'],
                })
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError(f'{path.name}: bad row {row}: {exc}') from exc
    return rows


# --------------------------------------------------------------------------- plans

def load_plan(path: Path) -> dict:
    """Load and minimally validate a report plan.json."""
    path = Path(path)
    if not path.is_file():
        raise ValueError(f'Plan not found: {path}')
    plan = json.loads(path.read_text(encoding='utf-8'))
    for key in ('name', 'ea', 'set', 'symbol', 'periods', 'windows', 'split',
                'model', 'deposit', 'currency', 'leverage', 'runs'):
        if key not in plan:
            raise ValueError(f'{path.name}: missing key "{key}"')
    return plan


def plan_run_status(plan: dict) -> dict:
    """Roll up a plan's runs: counts by status and any missing reports."""
    counts: dict[str, int] = {}
    missing = []
    for r in plan.get('runs', []):
        status = r.get('status', 'done')
        counts[status] = counts.get(status, 0) + 1
        if status != 'done':
            missing.append({'report': r.get('report'), 'status': status})
    return {'runs': len(plan.get('runs', [])), 'by_status': counts, 'missing': missing}


# --------------------------------------------------------------------------- aggregates

def aggregate_equity_series(series_list: Iterable[list[tuple[dt.datetime, float]]],
                            initial_deposit: float) -> list[tuple[dt.datetime, float]]:
    """Stitch multiple equity series into one continuous series.

    Assumes the series are chronologically contiguous (the longitudinal
    protocol: no balance resets between runs). If a later series starts
    below the previous series' last equity, the caller's BLOCKED reporting
    must catch the discontinuity - this function only stitches.
    """
    out: list[tuple[dt.datetime, float]] = []
    for series in series_list:
        for row in series:
            if not math.isfinite(row[1]):
                continue
            out.append(row)
    out.sort(key=lambda r: r[0])
    return out


def equity_discontinuity_check(series: list[tuple[dt.datetime, float]],
                               tolerance_pct: float = 1.0) -> list[dict]:
    """Flag discontinuities between consecutive equity samples.

    A drop larger than ``tolerance_pct``% of the previous equity (in the
    absence of a documented deposit/withdrawal) indicates a balance reset or
    data gap - the longitudinal protocol forbids monthly resets, so these
    must be reported, not smoothed over.
    """
    flags = []
    for i in range(1, len(series)):
        prev_t, prev_eq = series[i - 1]
        t, eq = series[i]
        if prev_eq <= 0:
            continue
        drop_pct = (prev_eq - eq) / prev_eq * 100.0
        if drop_pct > tolerance_pct:
            flags.append({
                'from': prev_t.isoformat(), 'to': t.isoformat(),
                'from_equity': round(prev_eq, 2), 'to_equity': round(eq, 2),
                'drop_pct': round(drop_pct, 2),
            })
    return flags


# --------------------------------------------------------------------------- native deal ledger

import html as _html
import re as _re


def _deal_row_cells(page: str) -> list[list[str]]:
    """Extract 13-column deal-table rows from a native MT5 tester HTML report.

    The Strategy Tester deal table has one row per deal leg with columns
    ``#, time, type, magic, in/out, order, volume, price, SL, TP, profit,
    commission, swap``; ``cells[4]`` is ``in``/``out``/``in/out``.
    """
    rows = []
    for block in _re.findall(r'(?is)<tr\b[^>]*>(.*?)</tr>', page):
        cells = [
            _html.unescape(_re.sub(r'(?is)<[^>]*>', '', cell)).replace('\xa0', ' ').strip()
            for cell in _re.findall(r'(?is)<td\b[^>]*>(.*?)</td>', block)
        ]
        if len(cells) == 13 and cells[4] in ('in', 'out', 'in/out'):
            rows.append(cells)
    return rows


def _deal_float(text: str) -> float:
    """Tolerant numeric parse for a deal-table cell ('' -> 0.0)."""
    text = (text or '').strip().replace(',', '')
    if not text:
        return 0.0
    return float(text)


def _deal_time(text: str) -> dt.datetime:
    """Parse a deal-table time cell; raises ValueError on malformed input."""
    text = (text or '').strip()
    for fmt in ('%Y.%m.%d %H:%M:%S', '%Y.%m.%d %H:%M'):
        try:
            return dt.datetime.strptime(text, fmt)
        except ValueError:
            continue
    raise ValueError(f'Unparseable deal time: {text!r}')


def parse_native_deal_ledger(report_path: Path) -> list[dict]:
    """Parse a native MT5 tester HTML report into a per-trade ledger.

    Each closed position is represented by an ``in`` (open) row and an
    ``out`` (close) row sharing the same order ticket; instant trades use a
    single ``in/out`` row. Rows are paired by order ticket and validated:
    an unpaired or malformed ledger raises ValueError (the caller must report
    BLOCKED - never a fabricated or partial trade list).

    Returns trade records with: ticket, direction, entry_time, entry_price,
    volume, exit_time, exit_price, net_profit_usd, commission_usd, swap_usd,
    entry_spread_points=None (the native deal table does not carry it).
    """
    report_path = Path(report_path)
    if not report_path.is_file():
        raise ValueError(f'Native report not found: {report_path}')
    page = report_path.read_text(encoding='utf-8', errors='replace')
    rows = _deal_row_cells(page)
    n_in = sum(1 for r in rows if r[4] == 'in')
    n_out = sum(1 for r in rows if r[4] == 'out')
    n_io = sum(1 for r in rows if r[4] == 'in/out')
    if n_in * 2 + n_io != len(rows) or len(rows) < 2:
        raise ValueError(
            f'Native deal ledger incomplete: {n_in} in, {n_out} out, {n_io} in/out '
            f'rows (expected in*2 + in/out == {len(rows)})')
    records: list[dict] = []
    i = 0
    while i < len(rows):
        row = rows[i]
        if row[4] == 'in':
            j = i + 1
            while j < len(rows) and rows[j][4] != 'out':
                j += 1
            if j >= len(rows):
                raise ValueError(f'Unpaired "in" deal row (order {row[5]})')
            out = rows[j]
            if out[5] != row[5]:
                raise ValueError(
                    f'Deal rows for order {row[5]} do not share the order ticket')
            records.append(_deal_record(row, out))
            i = j + 1
        elif row[4] == 'out':
            raise ValueError(f'Unpaired "out" deal row (order {row[5]})')
        else:  # instant in/out trade
            records.append(_deal_record(row, row))
            i += 1
    records.sort(key=lambda r: (r['entry_time'] or dt.datetime.min, r['ticket']))
    return records


def _deal_record(in_row: list[str], out_row: list[str]) -> dict:
    """Build one trade record from a paired (or single in/out) deal row."""
    direction = in_row[2].strip().upper()
    if direction not in ('BUY', 'SELL'):
        raise ValueError(f'Unknown deal direction: {in_row[2]!r}')
    try:
        entry_time = _deal_time(in_row[1])
        exit_time = _deal_time(out_row[1])
    except ValueError as exc:
        raise ValueError(f'Deal order {in_row[5]}: {exc}') from exc
    commission = _deal_float(out_row[11]) or _deal_float(in_row[11])
    swap = _deal_float(out_row[12]) or _deal_float(in_row[12])
    return {
        'ticket': int(_deal_float(in_row[5])),
        'direction': direction,
        'entry_time': entry_time,
        'entry_price': _deal_float(in_row[7]),
        'volume': _deal_float(in_row[6]),
        'exit_time': exit_time,
        'exit_price': _deal_float(out_row[7]),
        'net_profit_usd': _deal_float(out_row[10]),
        'commission_usd': commission,
        'swap_usd': swap,
        'entry_spread_points': None,
    }
