# TRADER — Quantitative Strategy Reliability & Robustness Program

**Status:** research infrastructure implemented and verified offline. Native MT5
phases are prepared and fail closed (BLOCKED) without a Windows terminal. LIVE
LOCKED. No strategy, preset or risk-parameter changes; the canonical EA and the
frozen baseline are preserved.

## Goal

Transform the existing Trader strategy into a scientifically evaluated,
capital-preserving, execution-aware, robust trading candidate — prioritizing
sustainable expectancy, robustness, risk-adjusted returns and capital preservation
over historical profit. Reliability, not the highest backtest return.

## What exists here

The offline research tooling (Phases 1–6 analysis) and the one-click runner
(Phase 7), in `tools/robustness/`:

| Module | Phase | Purpose |
|---|---|---|
| `metrics.py` | 2/3/5 | Performance & risk metrics: drawdown, Sharpe, volatility, recovery factor, profit factor, expectancy, payoff, loss clustering, concentration. Pure functions, no dependencies. |
| `forensics.py` | 3 | Trade/position forensics: entry/exit quality, MAE/MFE, direction, sessions, regimes, execution-cost sensitivity, stop efficiency, duration, exposure/sizing, exceptional trades. |
| `robustness.py` | 5 | Chronological OOS, walk-forward, block-bootstrap Monte Carlo (loss-clustering preserving), cost/spread/commission stress, execution-delay, gap/adverse-execution scenarios, risk-of-ruin, equity drawdown distribution. |
| `registry.py` | 1 | Research-trial registry: every evaluated trial with data status (`inspected` vs `unseen`), tick model, contract, deposit, leverage, verdict; fingerprinted and validated. |
| `evidence.py` | 1/2/3 | Loading and validating repository evidence: equity CSVs, `results.csv`, plan.json, continuous-equity discontinuity checks, and the **native deal-ledger parser** (`parse_native_deal_ledger`) that turns a native tester HTML report into per-trade P&L. |
| `runner.py` | 7 | The one-click orchestrator: registry → evidence audit → longitudinal → forensics → robustness → capital protection → gates → ZIP. Checkpointed, resumable, atomic ZIP. |

Entry point: `RUN_ROBUSTNESS.bat` → `TRADER_ROBUSTNESS_RESULTS.zip`.

## Corrected research protocol

The integrated workflow was independently reviewed and corrected. The
protocol now enforces:

1. **True continuous-capital backtesting.** The longitudinal phase runs
   **ONE genuine uninterrupted Strategy Tester pass** over the whole window.
   Equity, positions, strategy state, compounding and risk exposure are
   preserved across the entire period. Monthly, quarterly and annual
   statistics are derived from that single continuous equity series.
   Independently reset monthly tests are **never** stitched into a fake
   continuous series.
2. **Evidence-driven acceptance gates.** Every gate value is computed from
   this run's actual evidence; missing evidence is **BLOCKED**, failed
   thresholds are **FAIL**. The historical baseline assessment (frozen
   reference) is kept separate from candidate approval. Critical risk
   protection never PASSes on a source-code token alone — it requires the
   native abstention reproduction.
3. **Correct trade-level statistics.** Trade expectancy, profit factor,
   block-bootstrap, drawdown distributions, risk of ruin, transaction-cost
   sensitivity, consecutive losses and concentration are computed from the
   **verified native trade ledger** (parsed from the tester report), never
   from monthly net totals. Where the ledger is unavailable, the analyses
   are reported BLOCKED.
4. **Complete forensics integration.** Forensics run on the native deal
   ledger and, where available, the instrumented-EA diagnostic CSV — but the
   instrumented data is used **only after a verified A/A decision-parity
   gate** (canonical vs instrumented deal ledgers must match exactly).
5. **Genuine robustness validation.** Chronological OOS and walk-forward run
   on the ordered native trade ledger. Transaction-cost stress uses a
   nonzero, evidence-derived per-trade cost (mean commission + swap from the
   ledger). Approximate statistical simulations (execution-delay,
   gap/adverse) are clearly separated from genuine native execution tests,
   which require MT5 and are BLOCKED otherwise.
6. **Proven native execution safety.** The runner reuses the complete
   validated RUN_TESTER workflow: DEMO verification, exact broker
   symbol/contract verification, history synchronization with the
   tester-only probe, graceful terminal shutdown before `/config`, fresh
   report verification, real-tick quality, bounded timeouts and safe
   restoration of the previous terminal state.
7. **Correct resume and evidence packaging.** Validated checkpoints restore
   completed phase outputs from disk, safely retry BLOCKED phases (or skip
   them with `--no-retry-blocked`), persist per-run progress, record
   source/settings/broker/window fingerprints, and replace the ZIP
   atomically.

## The frozen protocol

- **Canonical baseline:** Nyao Scalper fail-closed variant, WMMarkets `XAUUSD@`,
  M5, default risk profile, USD 3,000 deposit, leverage 1:100, real ticks,
  Aug–Oct 2026. Verified natively: net $113.34, 202 trades, 3.78% return,
  max equity DD 9.82%, Profit Factor 1.08, expectancy $0.56, Sharpe 1.10,
  Recovery Factor 0.36. Deal-ledger parity confirmed between original and
  fail-closed variants.
- **Inspected vs unseen:** the registry marks every trial. `reports/` 2022–2025
  studies use **generated** ticks and a different contract (XAUUSDm, $2000,
  1:500) — context only, never real-tick validation. Genuinely unseen data is
  only created by pre-registered forward runs.
- **No fabrication:** a run that cannot genuinely execute is BLOCKED with its
  evidence. Missing data is never invented or silently substituted.
- **ER0.15 is frozen, not promoted:** it improved in-sample metrics but lost
  money in the canonical Aug–Oct 2026 window.

## Acceptance gates (proposed research thresholds — NOT guarantees)

| Gate | Threshold | Verified baseline | Verdict |
|---|---:|---:|---|
| Out-of-sample Profit Factor | ≥ 1.30 | 1.08 | FAIL |
| Maximum equity drawdown | ≤ 10% | 9.82% | PASS |
| Sharpe Ratio | ≥ 1.50 | 1.10 | FAIL |
| Recovery Factor | ≥ 2.0 | 0.36 | FAIL |
| Positive expectancy after costs | yes | $0.56 | PASS |
| Positive under moderate cost stress | yes | not yet run | FAIL |
| Robust across chronological windows | yes | not yet run | FAIL |
| No unresolved critical risk-control defects | yes | static matrix verified | PASS |

The baseline **fails** the proposed PF, Sharpe and Recovery gates. Per the
program rules no candidate is forced to win: the honest verdict is **FAIL**
with a recommendation for further research, not promotion.

## Native phases still required (Windows + MT5)

The runner prepares and fails closed for these; they cannot run in a Linux
sandbox:

1. **Longitudinal** multi-year continuous-equity backtests (real-tick history
   availability for 2022–2025 on WMMarkets XAUUSD@ is unverified — report
   BLOCKED rather than substituting generated ticks).
2. **Instrumented-EA forensics** (MFE/MAE, entry diagnostics, post-stop ticks)
   with the A/A parity gate (718 trades / +$1,212.42) — instrumentation must
   not change baseline decisions.
3. **Native capital-protection reproduction** — the invalid-tick-metadata
   fail-closed gate has not yet been directly reproduced natively (the static
   abstention matrix is verified by tests).
4. **Walk-forward / OOS / Monte Carlo** on the native trade ledger and equity
   series produced by the longitudinal runs.

## Testing

`tests/test_robustness_*.py` — 93 offline tests covering metrics, forensics,
robustness, registry, evidence loading and the runner contract (one-click entry
point, safety fences, checkpoint/resume, no-fabrication rule, no third-party
dependencies). Full suite: 210 tests.

## Constraints honored

No new strategies, indicators, AI, ML, architectural layers or dependencies.
The canonical EA and presets stay frozen. Live trading is never enabled; no
broker orders are sent. Historical results never guarantee future profits.
