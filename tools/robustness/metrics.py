#!/usr/bin/env python3
"""Performance and risk metrics for the TRADER robustness research program.

Pure-Python, deterministic, no third-party dependencies. All functions are
pure: they never touch MT5, the network, or the filesystem, so every number
can be reproduced and unit-tested.

Two input shapes are supported:

- an **equity series**: an ordered list of (timestamp, equity) samples, as
  produced by the EA's TesterEquityLog (hourly balance/equity rows). Used for
  drawdown, Sharpe, volatility and return metrics.
- a **trade list**: an ordered list of per-trade net P&L in USD, as extracted
  from the MT5 deal ledger. Used for profit factor, expectancy, payoff,
  win rate, loss clustering and concentration metrics.

Every metric documents its assumptions. Missing or degenerate input returns
``None`` (or a documented sentinel) rather than fabricating a value.
"""
from __future__ import annotations

import math
import statistics
from typing import Iterable, Sequence


# --------------------------------------------------------------------------- helpers

def _clean(values: Iterable[float]) -> list[float]:
    """Finite floats only; NaN/inf are dropped (they carry no information)."""
    out = []
    for v in values:
        f = float(v)
        if math.isfinite(f):
            out.append(f)
    return out


def mean(values: Sequence[float]) -> float | None:
    vals = _clean(values)
    return sum(vals) / len(vals) if vals else None


def stdev(values: Sequence[float]) -> float | None:
    vals = _clean(values)
    return statistics.stdev(vals) if len(vals) >= 2 else None


def quantile(values: Sequence[float], q: float) -> float | None:
    """Linear-interpolation quantile (numpy 'linear' convention)."""
    vals = sorted(_clean(values))
    if not vals:
        return None
    if len(vals) == 1:
        return vals[0]
    pos = (len(vals) - 1) * q
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return vals[int(pos)]
    return vals[lo] + (vals[hi] - vals[lo]) * (pos - lo)


# --------------------------------------------------------------------------- equity-series metrics

def equity_return_pct(equity_series: Sequence[tuple], initial_deposit: float) -> float | None:
    """Overall return in percent: (last equity / initial deposit - 1) * 100.

    ``equity_series`` is an ordered sequence of (timestamp, equity) pairs.
    """
    if not equity_series or initial_deposit <= 0:
        return None
    last = float(equity_series[-1][1])
    if not math.isfinite(last):
        return None
    return (last / initial_deposit - 1.0) * 100.0


def equity_annualized_return_pct(equity_series: Sequence[tuple],
                                 initial_deposit: float) -> float | None:
    """CAGR-style annualized return in percent, from first to last equity.

    Assumes the series spans a contiguous calendar range with no deposits or
    withdrawals in between (the longitudinal protocol forbids balance resets).
    Returns None when the span is degenerate or the result is not finite.
    """
    if not equity_series or initial_deposit <= 0:
        return None
    first_ts, first_eq = equity_series[0]
    last_ts, last_eq = equity_series[-1]
    years = (last_ts - first_ts).total_seconds() / (365.25 * 86400.0)
    if years <= 0 or first_eq <= 0 or last_eq <= 0:
        return None
    ratio = last_eq / first_eq
    if ratio <= 0:
        return None
    ann = (ratio ** (1.0 / years) - 1.0) * 100.0
    return ann if math.isfinite(ann) else None


def equity_volatility_pct(equity_series: Sequence[tuple]) -> float | None:
    """Annualized volatility of hourly equity returns, in percent.

    Uses the standard deviation of simple log-free returns scaled to an
    annual basis (sqrt of periods per year). Assumes hourly samples.
    """
    if len(equity_series) < 3:
        return None
    equities = [float(e) for _, e in equity_series if math.isfinite(float(e)) and float(e) > 0]
    if len(equities) < 3:
        return None
    rets = [equities[i] / equities[i - 1] - 1.0 for i in range(1, len(equities))]
    sd = stdev(rets)
    if sd is None:
        return None
    periods_per_year = 365.25 * 24.0        # hourly samples
    return sd * math.sqrt(periods_per_year) * 100.0


def max_equity_drawdown_pct(equity_series: Sequence[tuple]) -> float | None:
    """Maximum peak-to-trough equity drawdown in percent (0..100).

    Uses the running peak of the equity series. 0.0 means no drawdown.
    """
    if not equity_series:
        return None
    peak = float('-inf')
    worst = 0.0
    for _, eq in equity_series:
        e = float(eq)
        if not math.isfinite(e):
            continue
        if e > peak:
            peak = e
        if peak > 0:
            dd = (peak - e) / peak * 100.0
            if dd > worst:
                worst = dd
    return worst if math.isfinite(worst) else None


def sharpe_ratio(equity_series: Sequence[tuple], risk_free_pct: float = 0.0,
                 periods_per_year: float = 365.25 * 24.0) -> float | None:
    """Annualized Sharpe ratio of hourly equity returns.

    Assumes the equity series is an ordered hourly sample with no gaps in
    trading time. ``risk_free_pct`` is an annual rate in percent. Returns
    None for degenerate series (fewer than 2 returns or zero volatility).
    """
    if len(equity_series) < 3:
        return None
    equities = [float(e) for _, e in equity_series if math.isfinite(float(e)) and float(e) > 0]
    if len(equities) < 3:
        return None
    rets = [equities[i] / equities[i - 1] - 1.0 for i in range(1, len(equities))]
    sd = stdev(rets)
    if sd is None or sd <= 0:
        return None
    m = mean(rets)
    if m is None:
        return None
    rf_period = risk_free_pct / 100.0 / periods_per_year
    excess = m - rf_period
    return (excess / sd) * math.sqrt(periods_per_year)


def recovery_factor(equity_series: Sequence[tuple]) -> float | None:
    """Recovery factor: total net profit / max drawdown in equity.

    Net profit = last equity - first equity (assumes no external deposits).
    Max drawdown is the peak-to-trough equity decline in the same series,
    measured in equity dollars against the running peak at the time of the
    trough (not the final peak).
    ``None`` when the series is degenerate or the drawdown is zero.
    """
    if not equity_series or len(equity_series) < 2:
        return None
    first = float(equity_series[0][1])
    last = float(equity_series[-1][1])
    net = last - first
    peak = float('-inf')
    max_dd_usd = 0.0
    for _, eq in equity_series:
        e = float(eq)
        if not math.isfinite(e):
            continue
        if e > peak:
            peak = e
        if peak > 0:
            dd_usd = peak - e
            if dd_usd > max_dd_usd:
                max_dd_usd = dd_usd
    if max_dd_usd <= 0:
        return None
    return net / max_dd_usd


def drawdown_duration_hours(equity_series: Sequence[tuple]) -> float | None:
    """Longest time (hours) equity stays below a prior peak, in the sample.

    Approximate: counts sample intervals between the peak and the recovery.
    Returns None when there is no drawdown at all.
    """
    if len(equity_series) < 2:
        return None
    peak = float('-inf')
    peak_ts = None
    longest = 0.0
    cur_start = None
    for ts, eq in equity_series:
        e = float(eq)
        if not math.isfinite(e):
            continue
        if e > peak:
            if cur_start is not None:
                dur = (ts - cur_start).total_seconds() / 3600.0
                if dur > longest:
                    longest = dur
                cur_start = None
            peak = e
            peak_ts = ts
        elif peak_ts is not None and e < peak:
            if cur_start is None:
                cur_start = ts
    if cur_start is not None:
        dur = (equity_series[-1][0] - cur_start).total_seconds() / 3600.0
        if dur > longest:
            longest = dur
    return longest or None


# --------------------------------------------------------------------------- trade-list metrics

def trade_stats(net_pl: Sequence[float]) -> dict:
    """Summary statistics over a per-trade net-P&L list (USD).

    Returns a dict with counts, gross profit/loss, profit factor, expectancy,
    payoff ratio, win rate and the mean/median/std of trade results. Degenerate
    inputs yield documented None values - never fabricated numbers.
    """
    vals = _clean(net_pl)
    if not vals:
        return {'trades': 0, 'net_usd': None, 'gross_profit': None,
                'gross_loss': None, 'profit_factor': None, 'expectancy': None,
                'payoff_ratio': None, 'win_rate_pct': None, 'mean': None,
                'median': None, 'stdev': None}
    wins = [v for v in vals if v > 0]
    losses = [v for v in vals if v < 0]
    gross_profit = sum(wins)
    gross_loss = -sum(losses)
    n = len(vals)
    return {
        'trades': n,
        'net_usd': round(sum(vals), 2),
        'gross_profit': round(gross_profit, 2) if wins else 0.0,
        'gross_loss': round(gross_loss, 2) if losses else 0.0,
        'profit_factor': round(gross_profit / gross_loss, 4) if gross_loss > 0 else None,
        'expectancy': round(sum(vals) / n, 4),
        'payoff_ratio': round(gross_profit / n / (gross_loss / len(losses)), 4)
                        if wins and losses and gross_loss > 0 else None,
        'win_rate_pct': round(100.0 * len(wins) / n, 2),
        'mean': round(sum(vals) / n, 4),
        'median': round(quantile(vals, 0.5) or 0.0, 4),
        'stdev': round(stdev(vals), 4) if stdev(vals) is not None else None,
    }


def profit_factor(net_pl: Sequence[float]) -> float | None:
    """Gross profit / gross loss. None when there are no losses (infinite PF
    is not a usable number) or no trades."""
    vals = _clean(net_pl)
    if not vals:
        return None
    gross_loss = -sum(v for v in vals if v < 0)
    if gross_loss <= 0:
        return None
    return sum(v for v in vals if v > 0) / gross_loss


def expectancy(net_pl: Sequence[float]) -> float | None:
    """Mean net P&L per trade in USD."""
    vals = _clean(net_pl)
    return sum(vals) / len(vals) if vals else None


def max_consecutive_losses(net_pl: Sequence[float]) -> int:
    """Longest run of consecutive losing trades."""
    best = cur = 0
    for v in _clean(net_pl):
        if v < 0:
            cur += 1
            best = max(best, cur)
        else:
            cur = 0
    return best


def loss_clustering(net_pl: Sequence[float], window: int = 5) -> dict:
    """Quantify loss clustering: how often losses arrive in adjacent runs.

    Reports the share of losing trades that are part of a consecutive-loss
    run of length >= 2, and the distribution of run lengths. This is the
    statistic block-bootstrap simulations must preserve.
    """
    vals = _clean(net_pl)
    if not vals:
        return {'losing_trades': 0, 'clustered_share_pct': None,
                'run_length_counts': {}, 'max_run': 0}
    runs: list[int] = []
    cur = 0
    for v in vals:
        if v < 0:
            cur += 1
        else:
            if cur:
                runs.append(cur)
                cur = 0
    if cur:
        runs.append(cur)
    losing = sum(1 for v in vals if v < 0)
    clustered = sum(r for r in runs if r >= 2)
    return {
        'losing_trades': losing,
        'clustered_share_pct': round(100.0 * clustered / losing, 2) if losing else None,
        'run_length_counts': {str(r): runs.count(r) for r in sorted(set(runs))},
        'max_run': max(runs) if runs else 0,
    }


def top_trade_concentration(net_pl: Sequence[float], top_n: int = 10) -> dict:
    """Share of total net P&L contributed by the top-N winning trades.

    A high share means the result depends on a few exceptional trades - a
    robustness red flag that must be reported, not hidden.
    """
    vals = sorted((v for v in _clean(net_pl) if v > 0), reverse=True)
    total = sum(_clean(net_pl))
    if not vals or total <= 0:
        return {'top_n': top_n, 'available_winners': len(vals),
                'top_sum_usd': None, 'share_pct': None}
    k = min(top_n, len(vals))
    top_sum = sum(vals[:k])
    return {
        'top_n': top_n,
        'available_winners': len(vals),
        'top_sum_usd': round(top_sum, 2),
        'share_pct': round(100.0 * top_sum / total, 2),
    }


def per_trade_return_pct(net_pl: Sequence[float], initial_deposit: float,
                         equity_series: Sequence[tuple] | None = None) -> list[float]:
    """Per-trade net P&L as a percent of the account equity at that time.

    Uses ``equity_series`` when available (mark-to-equity at trade time);
    otherwise divides by ``initial_deposit``. Returns one value per trade.
    """
    if initial_deposit <= 0:
        return []
    if equity_series and len(equity_series) >= len(net_pl):
        bases = [float(e) for _, e in equity_series[:len(net_pl)] if math.isfinite(float(e)) and float(e) > 0]
    else:
        bases = [initial_deposit] * len(net_pl)
    out = []
    for i, v in enumerate(_clean(net_pl)):
        base = bases[i] if i < len(bases) else initial_deposit
        out.append(v / base * 100.0 if base > 0 else 0.0)
    return out
