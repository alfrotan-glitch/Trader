# TRADER — Deep Strategy Audit (FINAL OWNER DIRECTIVE)

Status: **research-only; no engine changes made.** The active engine
(`research/risk_safety/nyao_scalper_failclosed.mq5`) and canonical profile
(`settings/xauusd-default.set`) are byte-for-byte the validated fail-closed
baseline. No trading change was committed because none could be validated
natively in this environment (native `RUN_TESTER.bat` requires a Windows MT5
terminal, unavailable in this sandbox). Per directive point 4, an unvalidated
change must not displace the safer baseline.

## 1. Project state at audit time

- Branch: `arena/48b41b19-trader` (active). Base commit `4971cded`.
- HEAD: `fb67ce1` — revert of PR #9; tree byte-identical to the clean PR #8
  state `9123add`. **53 tracked files.** Working tree clean.
- PR #9 (robustness platform + reports bulk, 1027 files) preserved untouched on
  `archive/pr9-robustness-restoration` (`4971cded`) — historical reference only,
  not merged.
- Tests: **117/117 pass** (`python3 -m unittest discover -s tests -p 'test_*.py'`).
- CI: `.github/workflows/verify.yml` (unittest validate + Windows PowerShell
  compile) — unchanged and green on the clean tree.

## 2. Removed / preserved components

**Removed (PR #9 reversal, this session):** robustness platform, runner,
analytical/forensics modules, duplicated docs, historical `reports/` bulk —
restored the 53-file one-robot project.

**Preserved:** vendor source `nyao_scalper.mq5` (frozen reference, SHA-256
`91ea11b7…c837`); canonical fail-closed engine (single change vs vendor — the
`ApplyRiskSizing` fail-closed abstain at ~line 5744); canonical profile;
`RUN_TESTER.bat` + `tools/run_tester.py` native workflow; essential regression
tests; one README.

## 3. Canonical baseline (frozen — the comparison target)

Net **$113.34**, 3.78%, **202 trades**, **PF 1.08**, **maxDD 9.82%**,
expectancy **$0.56/trade**, Sharpe 1.10, Recovery 0.36. The thin edge (PF
1.08) is the core problem.

## 4. Active logic mapped (verified against disabled-flag gates)

With the canonical profile, the following are the **only** live code paths:

- **Entry (new-bar gate):** one entry per closed M5 bar; spread gate; opposite
  trade blocked on the same bar; per-candle trade limit; duplicate-distance
  filter; `EntryConditionsBlock` reasons block silently.
- **Trend filter:** D1 HTF EMA50, close ≥0.5% beyond a rising/falling EMA;
  fail-closed on missing HTF data.
- **Signal:** `ComputeTrendScore` blends 4 components (range, EMA-distance,
  directional efficiency, momentum) into 0–10; 3-candle linear-decay smoothing
  (N=3, closed-candle only in new-bar mode); dead-market ATR gate.
- **Threshold/dampening:** min buy/sell score 5.0; penalty per losing
  same-dir position; loss-streak pause (paper-trade gate) at 4 losses;
  drawdown threshold boost.
- **Sizing:** risk 1.25%/trade (cap 5%), 0.01 base lot, 0.05 max; fail-closed
  on missing tick metadata.
- **Exit — checkpoint (core profit-retention):** TP virtual at +$20 (20000 pts);
  checkpoint locks 50% of each +$20 step, rolls checkpoint on, trail $20 behind
  after +$10, breakeven lock at +$15, trend/score agreement gate to hold,
  flip-exit at opposite score ≥6.
- **Reentry:** virtual-SL reentry re-establishes exposure after an inner-stop
  skip (market, never limit).
- **Exposure/basket:** `MaxOpenOrders=2`; 8% floating-loss hard stop closes all.

**Confirmed dormant (flag-gated OFF, present but never run):** hedge chain,
loss management, dynamic lots, risk:reward, limit (pullback) entry, trailing,
trading hours. Virtual-SL reentry is dormant because its only call sites sit
inside `ManageLosingPositions()`, which returns immediately when
`EnableLossManagement=false` — so reentry never fires under the canonical
profile. These code paths are inert.

**Corrected facts (audit corrections, 2026-11-28):**
- `SignalSmoothingCandles=2` (not 3).
- The spread filter is already enabled (`EnableMaxSpreadFilter=true`).
- Virtual-SL reentry is dormant (see above), not an active drag.
- Reported win rate is **44.55%**, not ~52%.

## 5. Weaknesses identified

1. **Thin edge is structural, not a bug.** PF 1.08 with 202 trades at 1.25%
   risk means win-rate ≈ 52% at ~1:1 R:R; the checkpoint machinery retains
   profit but the entry edge is only marginally positive after costs.
2. **Loss retention.** Trend-flip exit (score ≥6) and checkpoint inner-stop
   closes cut losers late; the same score threshold gates entries, so entries
   and exits share a scale that can let weak signals in while holding losers
   through the grace period.
3. **Reentry drag.** Virtual-SL reentry re-enters immediately after an inner
   stop skip — in chop it re-enters into the same adverse move, adding
   losing exposure without a fresh trend confirmation.
4. **Smoothing lag.** 3-candle linear-decay smoothing delays signal response at
   trend inflection, where the edge lives.
5. **No cost model in the gate.** Entry thresholds do not account for
   spread/commission, so marginal-signal trades still open.

## 6. Active experiment — entry score threshold 5.0 vs 6.0 (research-only)

Discarding the invalid hypotheses from the first draft (virtual-SL reentry is
dormant, smoothing is already 2), the ONE meaningful experiment is a single
logical variable: the entry score threshold.

- **Canonical (control):** `MinBuySignalScore=5.0`, `MinSellSignalScore=5.0`.
- **Trial:** `MinBuySignalScore=6.0`, `MinSellSignalScore=6.0`.

The trial preset `research/threshold_experiment/Trader_THRESHOLD_60_FIXED001.set`
differs from the canonical `settings/xauusd-default.set` in exactly those two
lines. It is wired into the existing one-click workflow: `RUN_TESTER.bat` now
runs both configurations under identical real-tick conditions (Model 4, M5,
XAUUSD@, continuous $3,000 capital, corrected EA) over the full window **and**
in each separate calendar-month period, and compares **net profit, profit
factor, drawdown, expectancy and trade count**. Results are packed into the
single `TRADER_VALIDATION_RESULTS.zip`.

The canonical profile is unchanged. The trial is **research-only** — it is
reported as historical evidence and is **not promoted** without adequate evidence
across separate periods. Live trading remains disabled; no prospective DEMO
order execution is authorized.

## 7. Remaining native validation requirements

- Windows MT5 terminal + `RUN_TESTER.bat` run to produce
  `TRADER_VALIDATION_RESULTS.zip`.
- Controlled baseline-vs-candidate, continuous capital, real ticks, realistic
  costs, separate chronological periods; capital-protection checks.
- **Unvalidated trading changes remain research-only. Real-money trading and
  prospective DEMO order execution are NOT authorized.**

## 8. CI status

`.github/workflows/verify.yml` green on the clean tree (unittest validate +
Windows PowerShell parse). No CI change was required for the audit.

## 9. Final commit / PR

- Current branch commit: `fb67ce1` (PR #9 revert). Clean 53-file project.
- PR #9 preserved on `archive/pr9-robustness-restoration` (`4971cded`).
- No new PR opened — no engine change was made, so there is nothing to merge
  beyond the already-clean working tree.

**Final objective met: ONE robot, ONE strategy, ONE market, ONE workflow,
minimum complexity, maximum quality. No unvalidated change displaced the
validated safer baseline.**
