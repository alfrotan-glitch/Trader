# Task 07 — Risk-Sizing Fail-Closed (single safety fix)

**Status:** source fix + static regression tests complete. **NO MT5 compile / backtest yet. LIVE LOCKED.**

## Why this exists

`research/risk_readiness/README.md` names the one required source edit before any live
consideration: the **`ApplyRiskSizing` fail-open**. This task implements that single fix and
nothing else.

## The defect (verified in the pinned source)

`nyao_scalper.mq5` (frozen upstream, SHA-256 `91ea11b7…c837`) sizes every trade from equity when
`RiskPerTradePct > 0`. `RiskSizedLot()` returns **-1** when the symbol's tick metadata is not ready
(`tickValue <= 0 || tickSize <= 0 || _Point <= 0`) — i.e. the per-trade risk cannot be judged.

The original `ApplyRiskSizing` treated that as "can't judge - keep the lot":

```mql5
if(sized < 0) return true;   // can't judge - keep the lot
```

It then opened the trade at the **unsized `BaseLotSize`**. On a profile that risk-sizes, that is a
silent breach of `RiskPerTradePct`: the position is sized for a risk that was never computed. This is
a fail-open safety defect, not a strategy change.

## The controlled fix (one gate, one file)

`research/risk_safety/nyao_scalper_failclosed.mq5` is the upstream source with **exactly one**
change — the `if(sized < 0)` branch now refuses the entry instead of trading unsized:

```mql5
if(sized < 0)
{
    LogPrint("[RISK SIZING] Entry skipped: symbol tick metadata not ready (tick value / tick size / point) - "
             "cannot size the lot to RiskPerTradePct ", DoubleToString(RiskPerTradePct, 2), "%; no unsized entry");
    return false;
}
```

- **Scope:** a safety gate only. With valid tick metadata (`sized >= 0`) every path — sizing, the
  minimum-lot rule, `MaxRiskPerTradePct`, the dashboard — is byte-for-byte the original behavior.
- **No strategy change:** no entry, exit, checkpoint, SL/TP, lot or indicator input is altered.
- **The original `nyao_scalper.mq5` is byte-for-byte unchanged** and remains the pinned upstream.
- The dashboard already reports `Lot: waiting for symbol data` in this state; the gate makes the
  entry path consistent with that visible state instead of trading through it.

## When the gate is active

Only when `RiskSizingApplies()` is true (`RiskPerTradePct > 0`, or R:R risk mode with a point/ATR
input). The shipped `settings/xauusd-default.set` has `RiskPerTradePct=1.25`, so the default profile
is covered. The fixed-lot research presets (`RiskPerTradePct=0`) are unaffected — they do not risk-size
and take the `!RiskSizingApplies()` early return, exactly as before.

## One-click compile only (no automatic MT5 startup)

1. Open the WMMarkets **DEMO** MT5 application manually once and confirm the account is connected.
2. From an up-to-date copy of Trader, double-click **`INSTALL_RISK_SAFETY.bat`**.
3. It verifies the SHA-256 of the unchanged original EA, the new variant and the preset; selects the
   one unambiguous installed MetaEditor + MT5 data folder; backs up any old files; installs the
   variant in `MQL5/Experts/TraderResearch`; compiles it with MetaEditor; and writes a receipt in
   `local_runs/risk_safety`.
4. It **does not launch MT5, attach an EA, run a test or send an order**, and never replaces
   `MQL5/Experts/Trader/nyao_scalper.ex5`.

If several terminals are registered and selection is ambiguous, it fails closed. Advanced command
with an explicit data folder:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\tools\install_risk_safety.ps1 -DataFolder "C:\Users\...\MetaQuotes\Terminal\<id>"
```

## Compare in the *manual* Strategy Tester

The fix changes behavior **only** when tick metadata is missing at entry time. On a normal,
synchronized symbol the two EAs trade identically. To confirm that, run both with the **identical**
`Trader_RISK_SAFETY_DEFAULT.set` (= the shipped default profile):

| Setting | Value |
|---|---|
| Expert (control) | `Trader\nyao_scalper` |
| Expert (fix) | `TraderResearch\nyao_scalper_failclosed` |
| Symbol / period | `XAUUSD@` / M5 |
| Dates | a short window (e.g. one month) |
| Modeling | Every tick based on real ticks |
| Deposit / leverage | USD 3,000 / 1:100 |
| Inputs (BOTH) | Load `Trader_RISK_SAFETY_DEFAULT.set` |

**Acceptance:** with a synchronized symbol, trade count, entries, exits and net P&L should match the
control (the gate never fires). The fix is only observable in the missing-metadata state, which a
healthy tester run does not produce. A divergence on a healthy run means the gate is firing
unexpectedly — stop and inspect the Journal for `[RISK SIZING] Entry skipped: symbol tick metadata
not ready`.

## Decision rules

- This is a **safety** fix, not a profit claim. It is expected to change results only in the
  missing-metadata edge case; a healthy backtest should be identical to the control.
- No parameter search, no additional indicators, no session gates, no TP/SL tuning.
- The fix does **not** bound market gaps or slippage (e.g. the observed -$70.92 stop fill). It only
  guarantees a position is never opened without a computed risk size.
- **Do not trade REAL.** The variant is research-only until a native MetaEditor compile succeeds and
  the healthy-run parity check passes.

## Verification in CI

`tests/test_risk_safety_failclosed.py` checks: the upstream source is unchanged; the variant differs
from it by exactly the one fail-closed gate (reconstructs the original by removing the gate); the
gate returns `false` (refuses) on the missing-metadata path and logs `[RISK SIZING]`; the original
still contains the fail-open `return true`; and the installer is fail-closed (no terminal launch, no
`OrderSend`, no `AlgoTrading`). Static tests prove source and installer integrity, **not** MQL5
runtime behavior or profit.

Original author/source: Elriz Wiraswara, BSD-3-Clause license, `nyao_scalper.mq5` at repository root.
