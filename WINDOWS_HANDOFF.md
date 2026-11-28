# Trader — Exact Windows Handoff (native validation)

**For:** the owner, on a Windows machine with the WMMarkets **DEMO** MT5 terminal and the pinned
historical data already used by the existing reports.

**What this is:** the single, exact sequence to complete the remaining native validation, reusing
the existing installers and Strategy Tester workflow. No new system, no new scripts, no duplicated
work. **LIVE remains unauthorized until these pass and the owner explicitly approves.**

**Precondition:** `git pull --ff-only origin arena/40a85786-trader` (or the PR merge), then open the
WMMarkets DEMO MT5 manually once and confirm the account is connected.

---

## Step 1 — Compile the corrected EA (action 3 of the task)

```
INSTALL_RISK_SAFETY.bat
```

This runs `tools\install_risk_safety.ps1`, which hash-verifies the vendor source, the corrected
variant and the profile, then compiles `nyao_scalper_failclosed.mq5` with MetaEditor. **The installer
now requires and reports all five conditions before success:**

- **0 compilation errors**
- **0 compilation warnings**
- **a fresh compile log** (rewritten by MetaEditor during this run — a stale log from an earlier
  compile fails closed)
- **a fresh EX5** (`nyao_scalper_failclosed.ex5` written during this run)
- **a valid compilation receipt** (`local_runs\risk_safety\<timestamp>\receipt.json`, read back and
  field-validated, including the log's hash and freshness)

If any condition fails, it stops and writes the compile log to `local_runs\risk_safety\<timestamp>\`.
The original `nyao_scalper.ex5` is never touched.

Note: MetaEditor's process exit code is printed for transparency only — it counts the number of
files compiled successfully, so a clean single-file compile returns **1**. It is recorded in the
receipt but is never used as the verdict; the five conditions above decide.

## Step 2 — Original vs corrected behavioral parity (task action 5)

Run both EAs in the **manual** Strategy Tester (`Ctrl+R`) with **identical** settings:

| Setting | Value |
|---|---|
| Expert A (control) | `Trader\nyao_scalper` |
| Expert B (corrected) | `TraderResearch\nyao_scalper_failclosed` |
| Symbol / period | `XAUUSD@` / M5 |
| Dates | one month (e.g. 2026-06-01 to 2026-06-30) |
| Modeling | Every tick based on real ticks |
| Deposit / leverage | USD 3,000 / 1:100 |
| Optimization / Forward | Off / No |
| Inputs (BOTH) | Load `Trader_RISK_SAFETY_DEFAULT.set` (= shipped default) |

**Acceptance:** on a healthy, synchronized symbol the gate must **not** fire and the two runs must
match on entries, exits, lot sizes, trade count, profit and drawdown. A divergence means the gate is
firing unexpectedly — stop and inspect the Journal for `[RISK SIZING] Entry skipped: symbol tick
metadata not ready`. Save both full HTML reports.

## Step 3 — Fail-closed risk-safety verification (task action 6)

Confirm the abstention paths behave at runtime (the static tests prove the code; this proves the
runtime). Use the same tester setup:

- **Missing/invalid risk metadata blocks entries** — with `RiskPerTradePct>0`, a symbol whose tick
  metadata is not ready must produce `[RISK SIZING] Entry skipped: symbol tick metadata not ready`
  and **no new entries** (the corrected gate).
- **Minimum lot exceeds the risk budget** — on a small deposit (e.g. USD 200) with the default
  profile, expect `[RISK SIZING] No new trades` / skipped entries: the robot **abstains, never
  forces a trade**.
- **Insufficient capital / invalid stop distance** — confirm the existing skip logs
  (`[ENTRY SKIPPED] SL distance ...`) still fire; these paths are unchanged by the fix.

## Step 4 — Two separate, single-variable comparisons

These are **two different comparisons with different variables**. Do not mix them: one isolates a
**strategy** change (the efficiency threshold), the other isolates a **position-sizing / risk-limit**
change. Both reuse existing frozen presets — **no parameter changes, no optimization**.

### Comparison A — Strategy variable: efficiency threshold ER0.00 vs ER0.15

Both presets are **fixed-lot** (`BaseLotSize=0.01`, `RiskPerTradePct=0`) and differ in **exactly one
input**: `MinEfficiencyToTrade`. This isolates the strategy variable.

| Preset | `MinEfficiencyToTrade` | Role |
|---|---|---|
| `research\entry_quality\Trader_ENTRY_GATE_FIXED001.set` | 0.00 | Control |
| `research\fresh_entry\Trader_FRESH_ER015_FIXED001.set` | 0.15 | Frozen comparison |

Run each on XAUUSD M5, real ticks, identical period/deposit/leverage, and record trade count, net,
PF, drawdown, win rate. **Do not tune the 0.15 threshold** — it is frozen. Any difference is the
efficiency filter's effect, not a risk-sizing effect (both use fixed lots).

### Comparison B — Position-sizing variable: default vs conservative risk profile

Both profiles use the **same gold M5 strategy** (identical entries, exits, indicators) and differ in
**exactly two risk-limit inputs**: `MaxOpenOrders` and `MaxRiskPerTradePct`. This isolates the
position-sizing / exposure variable — it is **not** a strategy change.

| Profile | `MaxOpenOrders` | `MaxRiskPerTradePct` | Worst-case exposure |
|---|---:|---:|---:|
| `settings\xauusd-default.set` | 2 | 5.0 | 10% (only on a $400 account) |
| `settings\xauusd-conservative.set` | 1 | 2.0 | 2% |

Run each on XAUUSD M5, real ticks, identical period/deposit/leverage, and compare trade count, net,
PF, drawdown. The conservative profile trades **fewer/smaller** positions by design; a lower return
with lower exposure is the expected, intended trade-off — not a strategy regression.

## Step 5 — Prospective DEMO (the only path to "validated")

Pre-register one forward-dated, **unseen** DEMO window (e.g. from the next broker-server date).
Run the **primary candidate** — gold M5, `settings\xauusd-default.set` (or the conservative
`settings\xauusd-conservative.set` for bounded exposure) on the **corrected** EA. Record entries,
exits, P&L, drawdown and any `[RISK SIZING]` messages. This, plus Steps 1–4 passing, is the
evidence that supports any generalization claim. **No live trading without explicit owner approval
after this.**

---

## What is NOT claimed

- Static tests (78/78 passing) prove source and arithmetic integrity **only**. They do **not** prove
  compilation, runtime behavior, broker execution, or profit.
- The +229.8% "Gold + USDJPY" figure is an arithmetic sum of independent monthly runs, **not** a
  verified shared-capital portfolio (see `STRATEGY_RECOMMENDATION.md`).
- No runtime risk path has been validated until Steps 1–3 pass on native MT5.
