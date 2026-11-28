# Trader — Windows validation handoff (one-click)

**For:** the owner, on a Windows machine with the WMMarkets **DEMO** MT5 terminal installed.

**The whole workflow is one action:**

```
RUN_TESTER.bat
```

The runner detects the MT5 terminal, MetaEditor and data folder, verifies the DEMO
environment, resolves and spec-checks XAUUSD, compiles both EAs through the validated
installers, runs the full Strategy Tester matrix with no GUI interaction, analyses every
result, and writes **one** file: `TRADER_VALIDATION_RESULTS.zip` (its folder opens
automatically). Upload that single ZIP. **No manual MT5 configuration, no screenshots,
no parameter changes. LIVE trading stays disabled throughout.**

**Precondition:** `git pull --ff-only origin main`, then — only if the terminal has never
been opened — open the WMMarkets DEMO MT5 once and confirm the account is connected. The
runner itself performs every subsequent check and will report precisely what is missing.

## What the runner validates (all tester-only, historical)

1. **Environment** — exactly one MT5 installation detected; safe preflight launch with
   chart EAs disabled (`Enabled=0`, `AllowLiveTrading=0`); DEMO account mode, flat account
   and broker verified via the MetaTrader5 API with bounded retries.
2. **Symbol + history** — XAUUSD resolved by exact name **and** contract spec (digits,
   point, min lot, stop level); the previously validated WMMarkets `XAUUSD@` is preferred
   when available and spec-compatible, and the resolved symbol is explicitly selected with
   `mt5.symbol_select` before any history request. Different broker specs are never treated
   as equivalent: ambiguous specs **BLOCK** the run with full evidence. Chart history is
   synchronized via the official `copy_rates_range` / `copy_rates_from_pos` APIs (UTC
   datetimes, bounded polling, chunked range requests) and verified with calendar-aware
   coverage: weekends/holidays never false-fail, genuine missing trading-session data does.
   If chart-history coverage is still incomplete, ONE isolated tester-only probe run
   forces the Strategy Tester synchronization, after which coverage is re-verified before
   any validation run. Full synchronization diagnostics are written to
   `environment/history_sync.json` immediately, before any BLOCK.
3. **Compilation** — the corrected EA via the validated fail-closed installer
   (`INSTALL_RISK_SAFETY.bat` engine: 0 errors, 0 warnings, fresh log, fresh EX5,
   receipt cross-checked); the original EA as a **tester-only guarded control** (it cannot
   run on a chart). Receipts and logs go into the ZIP.
4. **Parity** — original vs corrected under identical conditions; the deal ledger and
   summary must match exactly (the gate must not fire on a healthy symbol).
5. **Risk behaviour** — tiny deposit: the corrected EA must **abstain** (0 trades);
   healthy deposit: it must trade (the gate must not over-block); the original at a tiny
   deposit demonstrates the fail-open defect it fixes (evidence only).
6. **Comparisons** — ER0.00 vs ER0.15 (identical fixed-lot inputs, one variable);
   default vs conservative profile (same strategy, two risk-limit inputs).

Every test gets a **PASS / FAIL / BLOCKED** verdict in `verdicts.json` and the executive
summary. A run that cannot genuinely execute is **BLOCKED with its evidence** — nothing is
fabricated, and a missing report is never treated as success. The final recommendation is
evidence-based and always keeps the prospective DEMO stage separately authorized.

## Root cause of the previous `/config` hang (resolved)

The old automatic launch started the terminal with a tester config **before** the DEMO
session had synchronized with the trade server and selected the symbol — the tester began
with "not synchronized with trade server / cannot select symbol in Market Watch" (see the
repo's own `RUN_TESTER.bat` diagnostic history and `tools/diagnose_mt5.ps1`). The runner
does not repeat that: it verifies connectivity, account and symbol **first**, closes the
terminal gracefully, then launches each tester pass via `/config` with
`ShutdownTerminal=1`, a per-run timeout, one bounded retry, and fresh-report verification.
Unrelated terminals are never touched or killed.

## Manual fallback (only if the runner reports a blocked environment)

The runner's ZIP states exactly which check blocked. If a step must be run manually, the
exact parameters the runner uses are the ones documented below — they are the same frozen
presets and acceptance criteria, no tuning:

- **Compile:** `INSTALL_RISK_SAFETY.bat` (0 errors, 0 warnings, fresh log, fresh EX5,
  valid receipt). MetaEditor's exit code is informational only — a clean single-file
  compile returns **1**; the five conditions above decide.
- **Parity:** original control vs `TraderResearch\nyao_scalper_failclosed`, XAUUSD M5,
  real ticks, identical `Trader_RISK_SAFETY_DEFAULT.set`, deposit USD 3,000 / 1:100. The
  two runs must match on entries, exits, lots, trade count, profit and drawdown.
- **Risk behaviour:** tiny deposit (e.g. USD 100–200) with the default profile → expect
  abstention (`[RISK SIZING]` skip messages, no trades); healthy deposit → trades.

## Robustness research workflow (RUN_ROBUSTNESS.bat)

A second, complementary one-click entry point runs the **Quantitative Strategy
Reliability & Robustness Program**. The owner runs one BAT file and uploads one ZIP
(`TRADER_ROBUSTNESS_RESULTS.zip`):

```
RUN_ROBUSTNESS.bat
```

It executes seven checkpointed phases (resumable with `--resume`; no manual MT5
configuration, no parameter changes, live trading stays disabled):

1. **Registry** — freezes the research-trial registry (`registry/trial_registry.json`):
   every evaluated trial with its data status (`inspected` vs genuinely `unseen`),
   tick model, contract, deposit, leverage and verdict. Generated-tick studies are
   never treated as real-tick validation.
2. **Evidence audit** — audits the repository's own historical evidence (plans,
   `results.csv`, equity CSVs) and records provenance and any missing artifacts.
3. **Longitudinal** — native multi-year continuous-equity backtests with monthly
   diagnostics, stitched into one continuous equity series (no monthly balance
   resets). Any month that cannot genuinely run is reported **BLOCKED**, never
   fabricated or silently substituted.
4. **Forensics** — trade/position forensics (entry/exit quality, MAE/MFE, direction,
   sessions, regimes, stop efficiency, duration, exposure, exceptional trades) on the
   produced equity/deal data; trade-level detail requires the instrumented-EA
   diagnostic CSV and is reported as a limitation when unavailable.
5. **Robustness** — chronological out-of-sample split, walk-forward, block-bootstrap
   Monte Carlo (preserving loss clustering), transaction-cost stress, execution-delay
   tests, spread/commission sensitivity, gap and adverse-execution scenarios, and
   risk-of-ruin under explicitly documented assumptions.
6. **Capital protection** — static verification of the fail-closed risk-sizing matrix
   and source fingerprints; native reproduction of the invalid-tick-metadata path is
   reported **BLOCKED** until performed on Windows.
7. **Gates & pack** — evaluates the frozen acceptance gates (out-of-sample PF ≥ 1.30,
   max equity DD ≤ 10%, Sharpe ≥ 1.50, Recovery Factor ≥ 2.0, positive expectancy,
   positive under cost stress, robustness across windows, no critical risk defects)
   and writes the executive summary plus the credential-safe evidence ZIP.

The acceptance gates are **proposed research thresholds, not guarantees**. The
verified native baseline (Aug–Oct 2026: net $113.34, 202 trades, PF 1.08, max DD
9.82%, Sharpe 1.10, Recovery Factor 0.36) currently **fails** the PF, Sharpe and
Recovery gates; the runner reports this honestly as **FAIL** with a recommendation
for further research rather than forcing a winner. Historical results never
guarantee future profits, and no candidate is promoted on in-sample evidence.
- **Comparison A (strategy):** `research\entry_quality\Trader_ENTRY_GATE_FIXED001.set`
  (ER0.00) vs `research\fresh_entry\Trader_FRESH_ER015_FIXED001.set` (ER0.15) — fixed-lot,
  differing in exactly `MinEfficiencyToTrade`. Frozen; do not tune.
- **Comparison B (sizing):** `settings\xauusd-default.set` vs
  `settings\xauusd-conservative.set` — same strategy, differing in exactly
  `MaxOpenOrders` and `MaxRiskPerTradePct`.
- **Prospective DEMO:** a separate, explicitly authorized, forward-dated unseen window on
  the primary candidate. Historical backtest results are **not** prospective DEMO
  performance; no live trading without explicit owner approval after that stage passes.

## What is NOT claimed

- Static tests and this runner prove **historical tester behaviour** only. They do **not**
  prove broker execution quality, slippage, or profitability.
- The +229.8% "Gold + USDJPY" figure is an arithmetic sum of independent monthly runs,
  **not** a verified shared-capital portfolio (see `STRATEGY_RECOMMENDATION.md`).
- No runtime risk path is validated until the native runs above pass, and live trading
  remains unauthorized regardless.
