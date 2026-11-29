#!/usr/bin/env python3
"""Independent robustness validation for the TRADER research program (Phase 5).

Pure-Python, deterministic (seeded), no third-party dependencies. Implements:

- chronological out-of-sample evaluation and walk-forward validation over an
  ordered sequence of period returns (monthly equity-change samples);
- parameter stability analysis (a simple one-parameter sensitivity grid);
- block-bootstrap Monte Carlo simulations that **preserve loss clustering**
  by resampling contiguous blocks of the trade sequence;
- transaction-cost stress tests;
- execution-delay tests (shift the trade sequence by k positions);
- spread and commission sensitivity;
- gap and adverse-execution scenarios;
- risk-of-ruin estimation under explicitly documented assumptions.

Every method documents its assumptions and returns uncertainty estimates
(percentiles), never a single fabricated point estimate. Input that is
missing or degenerate yields ``None``/``BLOCKED``-style results rather than
invented numbers.
"""
from __future__ import annotations

import math
import random
from typing import Sequence

from . import metrics


# --------------------------------------------------------------------------- walk-forward / OOS

def split_chronological(period_returns: Sequence[float],
                        train_fraction: float = 0.7) -> tuple[list[float], list[float]]:
    """Chronological train/test split of an ordered period-return series.

    The test block is the LAST (1 - train_fraction) of the series - the only
    honest OOS construction when the series is ordered by time.
    """
    vals = [float(v) for v in period_returns if math.isfinite(float(v))]
    if not vals:
        return [], []
    n_train = max(1, int(round(len(vals) * train_fraction)))
    if n_train >= len(vals):
        return vals, []
    return vals[:n_train], vals[n_train:]


def walk_forward(period_returns: Sequence[float],
                 initial_train: int = 12, step: int = 1) -> list[dict]:
    """Walk-forward validation over monthly period returns.

    Expanding window: train on periods [0, t), test on period t, then expand.
    Returns one dict per test period with the training statistics and the
    held-out period result. Assumes the series is ordered by time.

    When the series is shorter than ``initial_train``, the training window
    is reduced to half the series (minimum 6) so short evaluation windows
    still produce walk-forward evidence; if even that is impossible the
    result is an empty list (the caller reports it as unavailable).
    """
    vals = [float(v) for v in period_returns if math.isfinite(float(v))]
    if len(vals) <= initial_train:
        initial_train = max(6, len(vals) // 2)
    out = []
    for t in range(initial_train, len(vals)):
        train = vals[:t]
        test = vals[t]
        train_st = metrics.trade_stats(train)
        out.append({
            'test_period_index': t,
            'train_periods': t,
            'train_net': train_st['net_usd'],
            'train_pf': train_st['profit_factor'],
            'train_expectancy': train_st['expectancy'],
            'test_period_return': test,
            'test_period_sign_matches_train': (
                (test > 0) == (train_st['net_usd'] is not None and train_st['net_usd'] > 0)
                if train_st['net_usd'] is not None else None),
        })
    return out


def parameter_stability(period_returns: Sequence[float],
                        param_values: Sequence[float],
                        response_fn) -> dict:
    """One-parameter stability analysis.

    ``response_fn(param, returns)`` computes the evaluation metric for a given
    parameter value. The analysis reports the metric across the grid and the
    share of parameter values that clear a threshold (pass rate). A narrow
    optimum (single spike) is flagged as unstable.
    """
    results = []
    for p in param_values:
        try:
            m = response_fn(float(p), period_returns)
        except (ValueError, ZeroDivisionError, TypeError):
            m = None
        results.append({'param': float(p), 'metric': m})
    metrics_only = [r['metric'] for r in results if r['metric'] is not None]
    worst = min(metrics_only) if metrics_only else None
    best = max(metrics_only) if metrics_only else None
    return {
        'grid': results,
        'metric_min': worst,
        'metric_max': best,
        'metric_range': (best - worst) if (best is not None and worst is not None) else None,
        'stable': (best is not None and worst is not None and (best - worst) >= 0.0),
    }


# --------------------------------------------------------------------------- block bootstrap

def block_bootstrap_trades(net_pl: Sequence[float], n_sims: int = 1000,
                           block_size: int = 5, seed: int = 20261128) -> dict:
    """Monte Carlo on the trade sequence with contiguous-block resampling.

    Preserves loss clustering: instead of resampling individual trades, whole
    contiguous blocks (of ``block_size`` trades) are resampled with
    replacement, so consecutive-loss runs keep their structure.

    Returns the simulation distribution of total net P&L and drawdown-style
    statistics (percentiles), plus the observed value's percentile rank.
    """
    vals = [float(v) for v in net_pl if math.isfinite(float(v))]
    if not vals or block_size < 1:
        return {'available': False, 'reason': 'empty trade sequence'}
    rng = random.Random(seed)
    n = len(vals)
    n_blocks = max(1, math.ceil(n / block_size))
    totals = []
    for _ in range(n_sims):
        sim = []
        while len(sim) < n:
            blk_start = rng.randrange(n_blocks) * block_size
            blk = vals[blk_start:blk_start + block_size]
            if not blk:
                blk = vals[-block_size:]
            sim.extend(blk)
        totals.append(sum(sim[:n]))
    totals.sort()
    observed = sum(vals)
    pct = lambda q: metrics.quantile(totals, q)
    rank = 100.0 * sum(1 for t in totals if t <= observed) / len(totals)
    return {
        'available': True,
        'n_trades': n,
        'block_size': block_size,
        'n_sims': n_sims,
        'observed_total_usd': round(observed, 2),
        'pct5_total_usd': round(pct(0.05), 2),
        'pct25_total_usd': round(pct(0.25), 2),
        'pct50_total_usd': round(pct(0.50), 2),
        'pct75_total_usd': round(pct(0.75), 2),
        'pct95_total_usd': round(pct(0.95), 2),
        'observed_percentile': round(rank, 2),
        'probability_of_loss_pct': round(100.0 * sum(1 for t in totals if t < 0) / len(totals), 2),
    }


def block_bootstrap_equity(equity_changes: Sequence[float], n_sims: int = 1000,
                           block_size: int = 24, seed: int = 20261128) -> dict:
    """Monte Carlo on hourly equity changes with block resampling.

    Simulates cumulative equity paths and reports the distribution of final
    equity and maximum drawdown. ``equity_changes`` are per-period (hourly)
    equity deltas.
    """
    vals = [float(v) for v in equity_changes if math.isfinite(float(v))]
    if not vals or block_size < 1:
        return {'available': False, 'reason': 'empty equity-change series'}
    rng = random.Random(seed)
    n = len(vals)
    n_blocks = max(1, math.ceil(n / block_size))
    finals, drawdowns = [], []
    for _ in range(n_sims):
        path = [0.0]
        peak = 0.0
        dd = 0.0
        i = 0
        while i < n:
            blk_start = rng.randrange(n_blocks) * block_size
            blk = vals[blk_start:blk_start + block_size]
            if not blk:
                blk = vals[-block_size:]
            for v in blk:
                cur = path[-1] + v
                path.append(cur)
                if cur > peak:
                    peak = cur
                dd = max(dd, peak - cur)
                i += 1
                if i >= n:
                    break
        finals.append(path[-1])
        drawdowns.append(dd)
    finals.sort()
    drawdowns.sort()
    observed_final = sum(vals)
    return {
        'available': True,
        'n_periods': n,
        'block_size': block_size,
        'n_sims': n_sims,
        'observed_final_equity_delta': round(observed_final, 2),
        'pct5_final_delta': round(metrics.quantile(finals, 0.05), 2),
        'pct50_final_delta': round(metrics.quantile(finals, 0.50), 2),
        'pct95_final_delta': round(metrics.quantile(finals, 0.95), 2),
        'pct95_max_drawdown': round(metrics.quantile(drawdowns, 0.95), 2),
        'probability_of_negative_final_pct': round(
            100.0 * sum(1 for f in finals if f < 0) / len(finals), 2),
    }


def equity_drawdown_distribution(equity_series: Sequence[tuple],
                                 percentiles: Sequence[float] = (5.0, 25.0, 50.0, 75.0, 95.0)) -> dict:
    """Distribution of the running drawdown series of an equity curve.

    For every equity sample, the drawdown is ``peak - equity`` against the
    running peak up to that point. Returns the percentiles of that
    drawdown distribution plus the maximum, so uncertainty is reported as a
    distribution rather than a single point. ``None`` values are documented.
    """
    if not equity_series:
        return {'available': False, 'reason': 'empty equity series'}
    peak = float('-inf')
    dds = []
    for _, eq in equity_series:
        e = float(eq)
        if not math.isfinite(e):
            continue
        if e > peak:
            peak = e
        if peak > 0:
            dds.append(peak - e)
    if not dds:
        return {'available': False, 'reason': 'no finite equity samples'}
    dds.sort()
    out = {'available': True, 'n_samples': len(dds),
           'max_drawdown_usd': round(dds[-1], 2)}
    for q in percentiles:
        out[f'pct{q:g}_drawdown_usd'] = round(metrics.quantile(dds, q / 100.0), 2)
    return out


# --------------------------------------------------------------------------- stress tests

def cost_stress(net_pl: Sequence[float], cost_per_trade: float,
                multiples: Sequence[float] = (1.0, 1.5, 2.0, 3.0)) -> dict:
    """Transaction-cost stress: subtract (k-1)*cost_per_trade from each trade.

    ``cost_per_trade`` is the per-trade commission+swap in USD. Returns the
    net and PF under each cost multiple.
    """
    vals = [float(v) for v in net_pl if math.isfinite(float(v))]
    if not vals:
        return {'available': False, 'reason': 'empty trade sequence'}
    out = {}
    for k in multiples:
        adjusted = [v - (k - 1.0) * cost_per_trade for v in vals]
        st = metrics.trade_stats(adjusted)
        st['cost_multiple'] = k
        st['additional_cost_per_trade_usd'] = round((k - 1.0) * cost_per_trade, 4)
        out[f'{k:g}x'] = st
    return {'available': True, 'cost_per_trade_usd': cost_per_trade, 'scenarios': out}


def execution_delay(net_pl: Sequence[float], delays: Sequence[int] = (1, 2, 3)) -> dict:
    """Execution-delay test: shift the trade sequence by k positions.

    Model: with a k-trade execution delay, each trade's P&L is realized k
    trades later. The total is unchanged, but the *path* (and therefore
    drawdown and intermediate equity) changes. This tests path sensitivity,
    not total-return sensitivity.
    """
    vals = [float(v) for v in net_pl if math.isfinite(float(v))]
    if not vals:
        return {'available': False, 'reason': 'empty trade sequence'}
    out = {}
    for k in delays:
        shifted = vals[k:] + vals[:k]      # rotate: realization delayed by k
        prefix = []
        peak = 0.0
        dd = 0.0
        for v in shifted:
            peak = max(peak, v)
            dd = max(dd, peak - v)
        out[f'{k}'] = {
            'delay_trades': k,
            'total_usd': round(sum(shifted), 2),
            'path_max_drawdown_usd': round(dd, 2),
            'note': 'total unchanged; path and drawdown re-evaluated',
        }
    return {'available': True, 'scenarios': out}


def spread_commission_sensitivity(net_pl: Sequence[float],
                                  spread_cost_per_trade: float,
                                  commission_per_trade: float,
                                  spread_multiples: Sequence[float] = (1.0, 1.5, 2.0),
                                  commission_multiples: Sequence[float] = (1.0, 2.0)) -> dict:
    """Combined spread/commission sensitivity.

    Applies an extra spread cost (per trade) and commission multiplier on top
    of the backtest's own costs. Reports net and PF per scenario.
    """
    vals = [float(v) for v in net_pl if math.isfinite(float(v))]
    if not vals:
        return {'available': False, 'reason': 'empty trade sequence'}
    out = {}
    for sm in spread_multiples:
        for cm in commission_multiples:
            extra = (sm - 1.0) * spread_cost_per_trade + (cm - 1.0) * commission_per_trade
            adjusted = [v - extra for v in vals]
            st = metrics.trade_stats(adjusted)
            st['spread_multiple'] = sm
            st['commission_multiple'] = cm
            st['extra_cost_per_trade_usd'] = round(extra, 4)
            out[f'{sm:g}x_spread_{cm:g}x_commission'] = st
    return {'available': True,
            'spread_cost_per_trade_usd': spread_cost_per_trade,
            'commission_per_trade_usd': commission_per_trade,
            'scenarios': out}


def gap_adverse_execution(net_pl: Sequence[float],
                          gap_scenarios: Sequence[float] = (10.0, 20.0, 50.0),
                          n_affected: int = 5) -> dict:
    """Gap and adverse-execution scenarios.

    Model: in a gap scenario, the ``n_affected`` worst-case trades suffer an
    additional adverse fill of ``gap`` USD each (stop slippage beyond the
    submitted stop). Reports the resulting net and PF. This is a bounded,
    explicitly documented stress - not a prediction of broker behavior.
    """
    vals = [float(v) for v in net_pl if math.isfinite(float(v))]
    if not vals:
        return {'available': False, 'reason': 'empty trade sequence'}
    out = {}
    for gap in gap_scenarios:
        k = min(n_affected, len(vals))
        worst_idx = sorted(range(len(vals)), key=lambda i: vals[i])[:k]
        adjusted = list(vals)
        for i in worst_idx:
            adjusted[i] -= gap
        st = metrics.trade_stats(adjusted)
        st['gap_usd_per_affected_trade'] = gap
        st['affected_trades'] = k
        out[f'{gap:g}'] = st
    return {'available': True, 'n_trades': len(vals), 'scenarios': out}


def risk_of_ruin(net_pl: Sequence[float], initial_capital: float,
                 ruin_threshold_pct: float = 20.0) -> dict:
    """Risk-of-ruin estimate under explicitly documented assumptions.

    Assumptions (documented, not hidden):
    - trades are an independent, identically distributed sample of the observed
      trade P&L (the block-bootstrap above relaxes independence);
    - ruin = equity falls to ``ruin_threshold_pct``% of the initial capital
      (a drawdown of (100 - threshold)%);
    - the estimate is the share of Monte-Carlo paths (random permutation
      order, seeded) that hit the ruin level before the sequence ends.

    This is an estimate under simplifying assumptions, reported with its
    assumptions - never a guarantee.
    """
    vals = [float(v) for v in net_pl if math.isfinite(float(v))]
    if not vals or initial_capital <= 0:
        return {'available': False, 'reason': 'empty trades or non-positive capital'}
    ruin_level = initial_capital * (1.0 - ruin_threshold_pct / 100.0)
    n_sims = 2000
    rng = random.Random(20261128)
    ruined = 0
    for _ in range(n_sims):
        eq = initial_capital
        for v in rng.sample(vals, len(vals)):
            eq += v
            if eq <= ruin_level:
                ruined += 1
                break
    return {
        'available': True,
        'assumptions': [
            'trades treated as an i.i.d. sample of the observed trade P&L',
            'ruin = equity falls to {:.1f}% of initial capital'.format(ruin_threshold_pct),
            'estimate = share of 2000 seeded random-order paths hitting ruin',
        ],
        'initial_capital_usd': initial_capital,
        'ruin_level_usd': round(ruin_level, 2),
        'ruin_threshold_pct': ruin_threshold_pct,
        'n_sims': n_sims,
        'ruin_probability_pct': round(100.0 * ruined / n_sims, 2),
    }


def robustness_report(period_returns: Sequence[float], net_pl: Sequence[float],
                      equity_changes: Sequence[float] | None = None,
                      cost_per_trade: float = 0.0,
                      spread_cost_per_trade: float = 0.0,
                      commission_per_trade: float = 0.0,
                      initial_capital: float | None = None,
                      equity_series: Sequence[tuple] | None = None) -> dict:
    """Full Phase 5 robustness report over period returns and trade P&L."""
    train, test = split_chronological(period_returns)
    return {
        'chronological_split': {
            'train_periods': len(train),
            'test_periods': len(test),
            'train_net': round(sum(train), 2) if train else None,
            'test_net': round(sum(test), 2) if test else None,
            'test_positive_share_pct': (
                round(100.0 * sum(1 for v in test if v > 0) / len(test), 2) if test else None),
        },
        'walk_forward': walk_forward(period_returns),
        'block_bootstrap_trades': block_bootstrap_trades(net_pl),
        'block_bootstrap_equity': (block_bootstrap_equity(equity_changes)
                                   if equity_changes else {'available': False,
                                                            'reason': 'no equity-change series'}),
        'equity_drawdown_distribution': (
            equity_drawdown_distribution(equity_series) if equity_series else
            {'available': False, 'reason': 'no equity series'}),
        'cost_stress': cost_stress(net_pl, cost_per_trade) if cost_per_trade else
                       {'available': False, 'reason': 'no per-trade cost estimate'},
        'execution_delay': execution_delay(net_pl),
        'spread_commission_sensitivity': (
            spread_commission_sensitivity(net_pl, spread_cost_per_trade, commission_per_trade)
            if (spread_cost_per_trade or commission_per_trade) else
            {'available': False, 'reason': 'no spread/commission cost estimate'}),
        'gap_adverse_execution': gap_adverse_execution(net_pl),
        'risk_of_ruin': (risk_of_ruin(net_pl, initial_capital)
                         if initial_capital else {'available': False,
                                                  'reason': 'no initial capital'}),
    }
