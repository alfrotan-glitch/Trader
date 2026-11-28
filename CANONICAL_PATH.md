# Canonical Trader EA — Path to One Validated Robot

**Goal:** one simple, reliable, maintainable, validated EA. Not a platform. The original
vendor source and attribution are preserved unchanged.

## What stays frozen (the attribution baseline)

- `nyao_scalper.mq5` — the original vendor source, **byte-for-byte unchanged**, SHA-256 pinned
  (`91ea11b7…c837`). It is the provenance baseline and is never edited. All installers, tests and
  the setup script hash-verify it.
- `nyao_straddle.mq5` — the companion EA, likewise unchanged.
- `LICENSE` / attribution — retained.

## The single canonical candidate

**Nyao Scalper on gold (XAUUSD M5) with `settings/xauusd-default.set` (or the conservative
`settings/xauusd-conservative.set` for bounded exposure), plus the fail-closed risk-sizing safety
fix.**

This is the one strategy with a full 57-month verified record and the best risk-adjusted profile
(see `STRATEGY_RECOMMENDATION.md`). The fail-closed fix is the one accepted safety correction. The
conservative profile is the same edge with `MaxOpenOrders=1` and `MaxRiskPerTradePct=2.0`, bounding
worst-case simultaneous exposure to 2% of equity (see `VALIDATION_STATUS.md`).

## The corrected EA (canonical form, pending native validation)

`research/risk_safety/nyao_scalper_failclosed.mq5` is the canonical trading engine:

- Identical to the vendor source **except one safety gate** — when symbol tick metadata is missing,
  it refuses the entry instead of trading an unsized lot (the documented `ApplyRiskSizing` fail-open).
- With valid metadata, behavior is byte-for-byte the vendor source (verified by static tests).
- Installed via `INSTALL_RISK_SAFETY.bat` / `tools/install_risk_safety.ps1` (compile-only, fail-closed).

**Promotion rule:** once the fail-closed variant is (a) compiled with zero errors/warnings in the
native MetaEditor and (b) passes the original-vs-corrected behavioral-parity A/B on a healthy symbol,
it becomes the canonical EA for prospective DEMO validation. The vendor `nyao_scalper.mq5` remains
the frozen attribution baseline; the corrected variant is the maintained trading engine.

## What is NOT canonical (kept as evidence, not run)

- `settings/xauusd-high-risk.set` — same edge at double risk; rejected (deeper drawdown, no
  edge improvement).
- `settings/usdjpy-default.set` — optional second-chart *candidate*; the historical +229.8% is a
  sum of independent runs, **not** a verified shared-capital portfolio. Test only as a real
  two-chart forward demo.
- `settings/xauusd-straddle.set` — optional low-risk event add-on; not a core strategy.
- `research/` variants (entry-quality, diagnostics, exit-policy, fresh-entry, risk-readiness,
  stop-recovery, trade-forensics) — completed research evidence. They are documentation and
  isolated experiments, **not** permanent runtime copies. No new variants are added unless a new
  single hypothesis requires one.

## One-variable forward validation (the only remaining path to "validated")

1. **Native compile** the fail-closed variant (MetaEditor) — zero errors/warnings.
2. **Behavioral parity A/B** — original vs corrected, XAUUSD M5, identical broker/period/deposit/
   leverage/ticks/inputs, real ticks. On a healthy symbol the two must match (entries, exits, lots,
   trade count, P&L, drawdown). The gate must not fire.
3. **Fail-closed check** — confirm missing/invalid risk metadata blocks entries (the gate fires);
   confirm the existing minimum-lot, insufficient-capital and invalid-stop-distance paths still
   abstain (see `tests/test_risk_safety_failclosed.py`).
4. **One prospective DEMO** — the canonical candidate (gold default M5, fail-closed variant) on a
   forward-dated, unseen DEMO window, pre-registered. This is the only evidence that supports a
   generalization claim.

## Constraints honored

No new strategies, indicators, ML, architectural redesign, modules, dependencies, martingale,
hedge-chain activation, or live trading. No unsupported profitability claims. LIVE remains
unauthorized until prospective validation and explicit owner approval.
