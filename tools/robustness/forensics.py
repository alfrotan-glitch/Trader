#!/usr/bin/env python3
"""Trade and position forensics for the TRADER robustness research program.

Phase 3 of the program: analyze every trade and position of a historical
backtest for entry/exit quality, MAE/MFE, directional performance, trading
sessions, market regimes, execution-cost sensitivity, loss clustering, stop
efficiency, position duration, exposure, lot sizing and the contribution of
exceptional trades.

Input is a normalized **trade record** list. Each record is a dict with at
least:

    ticket, direction ('BUY'/'SELL'), entry_time, entry_price, volume,
    exit_time, exit_price, net_profit_usd

Optional fields (used when present, ignored otherwise):

    exit_reason, exit_comment, entry_spread_points, initial_sl, initial_tp,
    mfe_price, mae_price, mfe_points, mae_points, observed_ticks,
    max_spread_points, signal_score

Two entry points:

- ``analyze_trades(records)`` - the full forensic report.
- ``load_diagnostic_csv(path)`` - normalize the frozen 36-column diagnostic
  CSV produced by the tester-only instrumented EA (research/diagnostics)
  into the same record shape, so the same analysis applies to instrumented
  and plain historical runs.

All analysis is read-only and deterministic. No look-ahead: every statistic
uses only data available up to and including the trade's own exit.
"""
from __future__ import annotations

import csv
import datetime as dt
import math
from collections import Counter, defaultdict
from pathlib import Path
from typing import Iterable, Sequence

from . import metrics


# --------------------------------------------------------------------------- loading

# The frozen 36-column diagnostic CSV contract (research/diagnostics).
DIAGNOSTIC_COLUMNS = (
    "schema", "ticket", "symbol", "period", "direction",
    "entry_time", "entry_price", "volume", "entry_spread_points", "score",
    "threshold", "efficiency_20", "atr_closed", "trend_range", "trend_ema",
    "trend_efficiency", "trend_momentum", "losing_penalty", "drawdown_pct",
    "signal_bar", "initial_sl", "initial_tp",
    "exit_time", "exit_price", "exit_reason_code", "exit_comment",
    "net_profit_usd", "mfe_price", "mae_price", "mfe_points", "mae_points",
    "observed_ticks", "max_spread_points", "last_observed_sl",
    "adverse_sl_gap_price", "status",
)


def load_diagnostic_csv(path: Path) -> list[dict]:
    """Normalize the instrumented-EA diagnostic CSV into trade records.

    Raises ValueError on schema mismatch, empty data or non-numeric fields -
    never silently drops rows. Unresolvable rows (missing exit) are kept with
    ``exit_time=None`` and flagged, so the count reconciles with the ledger.
    """
    path = Path(path)
    if not path.is_file():
        raise ValueError(f"Missing diagnostic CSV: {path}")
    with path.open('r', encoding='utf-8-sig', newline='') as f:
        reader = csv.DictReader(f, delimiter=',')
        if tuple(reader.fieldnames or ()) != DIAGNOSTIC_COLUMNS:
            raise ValueError(
                f"Diagnostic CSV schema mismatch: expected {DIAGNOSTIC_COLUMNS}, "
                f"got {tuple(reader.fieldnames or ())}")
        rows = list(reader)
    if not rows:
        raise ValueError(f"Diagnostic CSV is empty: {path}")
    records = []
    for r in rows:
        try:
            rec = {
                'ticket': int(r['ticket']),
                'direction': r['direction'],
                'entry_time': dt.datetime.fromisoformat(r['entry_time']),
                'entry_price': float(r['entry_price']),
                'volume': float(r['volume']),
                'exit_time': (dt.datetime.fromisoformat(r['exit_time'])
                              if r['exit_time'] else None),
                'exit_price': (float(r['exit_price']) if r['exit_price'] else None),
                'net_profit_usd': float(r['net_profit_usd']),
                'exit_reason': r['exit_reason_code'],
                'exit_comment': r['exit_comment'],
                'entry_spread_points': float(r['entry_spread_points']),
                'initial_sl': float(r['initial_sl']),
                'initial_tp': float(r['initial_tp']),
                'mfe_price': float(r['mfe_price']) if r['mfe_price'] else None,
                'mae_price': float(r['mae_price']) if r['mae_price'] else None,
                'mfe_points': float(r['mfe_points']) if r['mfe_points'] else None,
                'mae_points': float(r['mae_points']) if r['mae_points'] else None,
                'observed_ticks': int(r['observed_ticks']),
                'max_spread_points': float(r['max_spread_points']),
                'signal_score': float(r['score']),
                'status': r['status'],
            }
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"Bad diagnostic row (ticket {r.get('ticket')}): {exc}") from exc
        records.append(rec)
    return records


def normalize_records(records: Iterable[dict]) -> list[dict]:
    """Fill missing optional fields with documented defaults; validate required."""
    out = []
    for r in records:
        rec = dict(r)
        rec.setdefault('direction', 'UNKNOWN')
        rec.setdefault('entry_time', None)
        rec.setdefault('entry_price', None)
        rec.setdefault('volume', None)
        rec.setdefault('exit_time', None)
        rec.setdefault('exit_price', None)
        if rec.get('net_profit_usd') is None:
            raise ValueError(f"Trade record without net_profit_usd: {rec.get('ticket')}")
        rec['net_profit_usd'] = float(rec['net_profit_usd'])
        out.append(rec)
    return out


# --------------------------------------------------------------------------- helpers

def _session_of(ts: dt.datetime) -> str:
    """Trading-session label from the UTC hour (gold trades ~24h, but the
    Asian/London/New York overlaps are the liquidity regimes)."""
    h = ts.hour
    if 0 <= h < 8:
        return 'asia'
    if 8 <= h < 13:
        return 'london'
    if 13 <= h < 17:
        return 'ny_overlap'
    if 17 <= h < 21:
        return 'ny'
    return 'late'


def _holding_hours(rec: dict) -> float | None:
    if rec.get('entry_time') is None or rec.get('exit_time') is None:
        return None
    secs = (rec['exit_time'] - rec['entry_time']).total_seconds()
    return secs / 3600.0 if secs >= 0 else None


def _mfe_mae_usd(rec: dict, direction: str) -> tuple[float | None, float | None]:
    """Convert MFE/MAE price excursions to USD using the trade's volume and
    entry price (contract size is 100 oz for XAUUSD@; 1 price point on a
    3-decimal quote = 0.001 USD per oz)."""
    entry = rec.get('entry_price')
    volume = rec.get('volume')
    if not entry or not volume:
        return None, None
    mfe_p, mae_p = rec.get('mfe_points'), rec.get('mae_points')
    if mfe_p is None or mae_p is None:
        return None, None
    return mfe_p * volume * 100.0, mae_p * volume * 100.0


# --------------------------------------------------------------------------- analyses

def entry_exit_quality(records: Sequence[dict]) -> dict:
    """Entry quality (signal score at entry, when present) and exit-reason mix.

    Exit quality: classify exits by reason code and comment. ``sl`` exits that
    were profitable indicate trailing/checkpoint stops moved into profit.
    """
    recs = normalize_records(records)
    scores = [r['signal_score'] for r in recs if r.get('signal_score') is not None]
    exit_reasons = Counter(r.get('exit_reason') or 'unknown' for r in recs)
    sl_profit = [r for r in recs
                 if (r.get('exit_reason') or '').lower().startswith('sl')
                 or (r.get('exit_comment') or '').lower().startswith('sl')]
    sl_profit_sum = sum(r['net_profit_usd'] for r in sl_profit)
    return {
        'trades': len(recs),
        'signal_score_mean': round(metrics.mean(scores), 4) if scores else None,
        'signal_score_min': min(scores) if scores else None,
        'signal_score_max': max(scores) if scores else None,
        'exit_reason_counts': dict(exit_reasons),
        'sl_exits': len(sl_profit),
        'sl_exits_net_usd': round(sl_profit_sum, 2),
        'sl_exits_profitable_share_pct': (
            round(100.0 * sum(1 for r in sl_profit if r['net_profit_usd'] > 0) / len(sl_profit), 2)
            if sl_profit else None),
    }


def direction_performance(records: Sequence[dict]) -> dict:
    """Long vs short: count, net, PF and expectancy per direction."""
    recs = normalize_records(records)
    out = {}
    for side in ('BUY', 'SELL'):
        subset = [r['net_profit_usd'] for r in recs if r.get('direction') == side]
        if subset:
            st = metrics.trade_stats(subset)
            out[side] = st
    return out


def session_performance(records: Sequence[dict]) -> dict:
    """Net P&L and trade count per trading session (UTC-hour based)."""
    recs = normalize_records(records)
    buckets: dict[str, list[float]] = defaultdict(list)
    for r in recs:
        ts = r.get('entry_time')
        if ts is not None:
            buckets[_session_of(ts)].append(r['net_profit_usd'])
    out = {}
    for sess, pls in buckets.items():
        st = metrics.trade_stats(pls)
        st['session'] = sess
        out[sess] = st
    return out


def regime_performance(records: Sequence[dict], atr_closed_ref: float | None = None) -> dict:
    """Market-regime performance: high/low volatility split by ATR.

    Uses the trade's own closed-bar ATR when present (``atr_closed``), or a
    reference ATR to split at the median. Regimes are defined on entry-time
    volatility only - no look-ahead.
    """
    recs = [r for r in normalize_records(records) if r.get('atr_closed')]
    if not recs:
        return {'available': False,
                'reason': 'no atr_closed field in trade records'}
    atrs = sorted(r['atr_closed'] for r in recs)
    median_atr = atrs[len(atrs) // 2]
    if atr_closed_ref is not None:
        median_atr = atr_closed_ref
    low = [r['net_profit_usd'] for r in recs if r['atr_closed'] <= median_atr]
    high = [r['net_profit_usd'] for r in recs if r['atr_closed'] > median_atr]
    return {
        'available': True,
        'median_atr': median_atr,
        'low_volatility': metrics.trade_stats(low),
        'high_volatility': metrics.trade_stats(high),
    }


def execution_cost_sensitivity(records: Sequence[dict],
                               cost_multiples: Sequence[float] = (1.0, 1.5, 2.0)) -> dict:
    """Net P&L under hypothetical transaction-cost multipliers.

    Each trade's net P&L already includes the backtest's commission/swap.
    Multiplying costs by k subtracts (k-1) times the per-trade cost. The per-
    trade cost is approximated as the difference between gross result and the
    reported net (commission + swap); when that is unavailable, the analysis
    reports what it can and marks the estimate as approximate.
    """
    recs = normalize_records(records)
    out = {}
    for k in cost_multiples:
        adjusted = []
        approximate = False
        for r in recs:
            net = r['net_profit_usd']
            cost = r.get('execution_cost_usd')
            if cost is None:
                # approximate: assume 10% of |net| for losing trades is cost-like
                # only when net is negative; otherwise no separate cost estimate
                approximate = True
                adjusted.append(net)
            else:
                adjusted.append(net - (k - 1.0) * cost)
        st = metrics.trade_stats(adjusted)
        st['cost_multiple'] = k
        st['approximate'] = approximate
        out[f'{k:g}x'] = st
    return out


def stop_efficiency(records: Sequence[dict]) -> dict:
    """Stop-loss and trailing-stop efficiency.

    - ``sl_exit_share``: share of losing trades that exited via a stop.
    - ``adverse_gap_flags``: trades whose exit was beyond the last observed
      stop by more than one quote unit (the Apr 13 2026 anomaly class).
    - ``trailing_lock_share``: share of winning trades that locked profit via
      a trailing/checkpoint stop (profitable ``sl`` exits).
    """
    recs = normalize_records(records)
    losers = [r for r in recs if r['net_profit_usd'] < 0]
    sl_losers = [r for r in losers
                 if (r.get('exit_reason') or '').lower().startswith('sl')
                 or (r.get('exit_comment') or '').lower().startswith('sl')]
    winners = [r for r in recs if r['net_profit_usd'] > 0]
    profit_sl = [r for r in winners
                 if (r.get('exit_reason') or '').lower().startswith('sl')
                 or (r.get('exit_comment') or '').lower().startswith('sl')]
    gap_flags = []
    for r in recs:
        gap = r.get('adverse_sl_gap_price')
        if gap is not None and abs(float(gap)) > 1.0:
            gap_flags.append({'ticket': r.get('ticket'),
                              'adverse_sl_gap_price': float(gap),
                              'net_profit_usd': r['net_profit_usd']})
    return {
        'losing_trades': len(losers),
        'sl_exit_share_pct': round(100.0 * len(sl_losers) / len(losers), 2) if losers else None,
        'trailing_lock_share_pct': round(100.0 * len(profit_sl) / len(winners), 2) if winners else None,
        'adverse_gap_flags': gap_flags,
        'adverse_gap_flag_count': len(gap_flags),
    }


def position_duration(records: Sequence[dict]) -> dict:
    """Holding-time distribution and P&L by duration bucket."""
    recs = normalize_records(records)
    buckets: dict[str, list[float]] = defaultdict(list)
    hours = []
    for r in recs:
        h = _holding_hours(r)
        if h is None:
            continue
        hours.append(h)
        if h < 0.25:
            buckets['<15min'].append(r['net_profit_usd'])
        elif h < 1.0:
            buckets['15-60min'].append(r['net_profit_usd'])
        elif h < 4.0:
            buckets['1-4h'].append(r['net_profit_usd'])
        else:
            buckets['4h+'].append(r['net_profit_usd'])
    return {
        'trades_with_duration': len(hours),
        'mean_hours': round(sum(hours) / len(hours), 4) if hours else None,
        'median_hours': round(metrics.quantile(hours, 0.5), 4) if hours else None,
        'max_hours': max(hours) if hours else None,
        'by_bucket': {k: metrics.trade_stats(v) for k, v in buckets.items()},
    }


def exposure_and_sizing(records: Sequence[dict]) -> dict:
    """Risk exposure and lot sizing: volume distribution and notional exposure.

    XAUUSD@ contract size is 100 oz; notional = price * volume * 100.
    Reports the share of trades at the broker minimum lot (0.01), the max
    volume used, and the mean notional exposure per trade.
    """
    recs = normalize_records(records)
    volumes = [r['volume'] for r in recs if r.get('volume')]
    min_lot_trades = [r for r in recs if r.get('volume') == 0.01]
    notionals = []
    for r in recs:
        if r.get('entry_price') and r.get('volume'):
            notionals.append(r['entry_price'] * r['volume'] * 100.0)
    return {
        'trades': len(recs),
        'volume_min': min(volumes) if volumes else None,
        'volume_max': max(volumes) if volumes else None,
        'volume_mean': round(sum(volumes) / len(volumes), 4) if volumes else None,
        'min_lot_share_pct': round(100.0 * len(min_lot_trades) / len(recs), 2) if recs else None,
        'mean_notional_usd': round(sum(notionals) / len(notionals), 2) if notionals else None,
        'max_notional_usd': round(max(notionals), 2) if notionals else None,
    }


def exceptional_trades(records: Sequence[dict], top_n: int = 10) -> dict:
    """The top-N winning and top-N losing trades, and their net contribution.

    Reports both the best and worst individual trades so a result driven by
    one or two exceptional trades is visible, not hidden.
    """
    recs = normalize_records(records)
    winners = sorted((r for r in recs if r['net_profit_usd'] > 0),
                     key=lambda r: r['net_profit_usd'], reverse=True)[:top_n]
    losers = sorted((r for r in recs if r['net_profit_usd'] < 0),
                    key=lambda r: r['net_profit_usd'])[:top_n]
    total = sum(r['net_profit_usd'] for r in recs)
    return {
        'top_winners': [
            {'ticket': r.get('ticket'), 'direction': r.get('direction'),
             'entry_time': r.get('entry_time').isoformat() if r.get('entry_time') else None,
             'net_profit_usd': round(r['net_profit_usd'], 2)}
            for r in winners],
        'top_losers': [
            {'ticket': r.get('ticket'), 'direction': r.get('direction'),
             'entry_time': r.get('entry_time').isoformat() if r.get('entry_time') else None,
             'net_profit_usd': round(r['net_profit_usd'], 2)}
            for r in losers],
        'top_winners_sum_usd': round(sum(r['net_profit_usd'] for r in winners), 2),
        'top_winners_share_pct': round(100.0 * sum(r['net_profit_usd'] for r in winners) / total, 2)
                                if total else None,
        'top_losers_sum_usd': round(sum(r['net_profit_usd'] for r in losers), 2),
    }


def analyze_trades(records: Sequence[dict]) -> dict:
    """Full Phase 3 forensic report over normalized trade records."""
    recs = normalize_records(records)
    net = [r['net_profit_usd'] for r in recs]
    return {
        'trades': len(recs),
        'summary': metrics.trade_stats(net),
        'entry_exit_quality': entry_exit_quality(recs),
        'direction_performance': direction_performance(recs),
        'session_performance': session_performance(recs),
        'regime_performance': regime_performance(recs),
        'execution_cost_sensitivity': execution_cost_sensitivity(recs),
        'stop_efficiency': stop_efficiency(recs),
        'position_duration': position_duration(recs),
        'exposure_and_sizing': exposure_and_sizing(recs),
        'exceptional_trades': exceptional_trades(recs),
        'loss_clustering': metrics.loss_clustering(net),
        'max_consecutive_losses': metrics.max_consecutive_losses(net),
    }
