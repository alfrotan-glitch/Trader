# Strategy Recommendation — Corrected Verdict

**Scope:** ranking the strategies already measured in this repository (`reports/`, `settings/`, `research/`). No new code, no new backtest. All numbers are the repository's own Strategy Tester results. **Each "total return" is the arithmetic sum of independent monthly runs, each month starting from a fresh $2,000 — NOT a compounded, shared-capital portfolio result.** 2022–2025 use ticks generated from 1-minute bars; 2026 uses 100% real ticks.

## Important correction on the Gold + USDJPY figure

The previously reported **+229.8%** for "Gold + USDJPY on one account" is an **arithmetic aggregation of two separate, independent sets of monthly backtests** (the MT5 Strategy Tester runs one EA at a time). It is **not** a verified shared-capital portfolio result: no single backtest ever ran both EAs on one account compounding one balance. The two charts would share one account's equity in live/forward use, so real combined drawdown, margin and sizing interaction are **not** established by these sums. The negative monthly correlation (≈ -0.36 since 2022) is a plausible diversification mechanism, but the 229.8% must **not** be described as a validated superior portfolio. It is a screening signal only, pending a genuine shared-capital prospective test.

## Ranking (single-market results are the verified ones)

| Rank | Strategy | Period | Total return* | Months up | Worst month | Drawdown | Verdict |
|---|---|---|---|---|---|---|---|
| 1 | Gold default M5 (`xauusd-default.set`) | 57 mo | +145.8% | 27/57 | -6.5% | 24.0% | **Best verified single-market strategy** |
| 2 | Gold high-risk M5 (`xauusd-high-risk.set`) | 57 mo | +252.2% | 27/57 | -15.7% | 41.6% | More return, same edge, much deeper DD — rejected |
| 3 | USDJPY M5 (`usdjpy-default.set`) alone | 57 mo | +84.0% | 25/57 | -6.9% | 18.8% | Weak/negative in recent years; partner candidate only |
| 4 | Straddle M1 (`xauusd-straddle.set`) | 2026 | +239.0% | 4/9 | -0.2% | 2.7% | Event-dependent; 82% from one crash — not a core |
| — | Gold default + USDJPY (sum of monthly runs) | 57 mo | +229.8% | 33/57 | -6.9% | 26.7% | **Screening signal only — NOT a verified portfolio** |

\*Arithmetic sum of independent monthly runs, each from a fresh $2,000. Not compounded.

## The core edge: gold default M5

`settings/xauusd-default.set` is the only strategy with a full 57-month, multi-year verified record and the best risk-adjusted profile:

- **Signal:** multi-hour trend score (range position, EMA distance, directional efficiency, net move) scored 0–10; enter when the side's score ≥ 5, only in the D1-trend direction (close ≥ 0.5% beyond a rising/falling EMA50).
- **Exit:** a +$20 *checkpoint* — if the score still agrees, hold and lock 50% of the move, step the checkpoint $20 further; otherwise close. Trailing $20 behind from +$10; smallest-profit lock from +$15; trend-flip exit at opposite score 6.
- **Risk:** 1.25% per trade (0.01 lot on $2,000), max 2 positions.
- **Measured:** +93.8% in Jan–Sep 2026 real ticks (M5), PF 1.23, max DD 19.2%; +65.3% in 2025. It loses in sideways years (2022 -5.3%, 2023 -9.0%).

This is the **single recommended candidate** for prospective DEMO validation.

## The one frozen, in-sample quality improvement (not yet promoted)

`MinEfficiencyToTrade = 0.15` (a pre-registered research threshold, **not** tuned) on the fresh-entry path, measured on the same 2026 real-tick history:

| | Baseline (0.00) | Trial (0.15) |
|---|---:|---:|
| Trades | 940 | 718 |
| Net | +$981.55 | **+$1,212.42** |
| Profit factor | 1.14 | **1.24** |
| Max equity DD | 17.87% | **14.71%** |
| Recovery factor | 1.50 | **2.23** |

Better expectancy, PF, drawdown and concentration — but **in-sample** (the threshold was selected after observing 2026). The repository correctly freezes it rather than shipping it as default. It is a **candidate for one prospective, forward-dated demo-only test**, not a shipped change. Do not tune the threshold.

## Rejected (do not promote)

| Candidate | Measured result | Why rejected |
|---|---|---|
| High-risk profile (2.5% risk) | +252.2% but DD 41.6%, worst month -15.7% | "Doubling the risk doubled the size of the edge, not the edge itself." Return per unit of drawdown unchanged. |
| Fixed broker TP (checkpoint off) | +$708.90 vs checkpoint +$1,212.42 (718 trades) | Win rate rose 8.4 pts but expectancy fell 41.5%; checkpoint won 8/10 months. Controlled single-variable A/B. |
| Risk target 0.5% / 5% | No improvement; 5% doubled lots to 0.02 and worsened PF/DD/concentration | The risk gate is not a profit lever; it does not widen stops. |
| Virtual-SL re-entry gate | Dormant (`EnableLossManagement=false`) | No executed effect. |
| M1 scalping / grid / tiny targets / other markets | Grids lost 160–530%; M1 profile lost up to 60%/mo | Rejected in the research log. |

## Recommended configuration for prospective DEMO validation (LIVE LOCKED)

1. **One hedging account**, one chart to start: **XAUUSD M5**, EA `nyao_scalper`, load `settings/xauusd-default.set` (MagicNumber 6926268).
2. Risk sizing at 1.25% per trade; `DrawdownScope = This EA's Own Trades`.
3. The USDJPY profile (`settings/usdjpy-default.set`) is an **optional second chart** to test as a genuine shared-capital pair in the forward demo — the historical +229.8% sum does **not** establish it. Test it as a real two-chart account, not as a sum.
4. The straddle (`xauusd-straddle.set`) is an optional low-risk event add-on, not a core strategy.

## Caveats

- Every figure here is **historical, in-sample**, and the profiles were designed on data that includes 2026. None of this is a live-trading authorization or a guarantee of future returns.
- **Combined figures are sums, not portfolios.** Any multi-chart claim requires a real shared-capital forward test.
- Small accounts are not covered: the gold stop is a fixed $20 move (0.01 lot ≈ 20% of a $100 account, ~10% of $200), and stop fills can gap (observed -$70.92 on a $20 planned loss). The documented forward path is a prospective, forward-dated DEMO holdout.
- The `ApplyRiskSizing` fail-open is now corrected in the `research/risk_safety/` variant (fail-closed); see `research/risk_safety/README.md`.

*Sources: `reports/` (all summaries and results.csv), `settings/*.set`, `research/*/README.md`, `README.md` (Research Log). Test suite: 72/72 pass.*
