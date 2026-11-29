# Trader

One maintained trading candidate: **Nyao Scalper, gold XAUUSD@, M5**, with the verified fail-closed risk-sizing correction. This is an MT5 Expert Advisor, not a trading platform.

## Owner workflow (Windows)

Keep the connected WMMarkets **DEMO** terminal open, flat, with automated chart trading disabled. From this repository:

```bat
git pull --ff-only origin main
RUN_TESTER.bat
```

Upload only `TRADER_VALIDATION_RESULTS.zip`. The existing native-verified tester runner installs, compiles and tests automatically. Its comparison presets are test controls, not additional supported strategies. Other retained launchers/tools are internal regression/support tooling, not the owner workflow.

## One candidate

- Maintained EA: `research/risk_safety/nyao_scalper_failclosed.mq5`.
- Default inputs: `settings/xauusd-default.set`.
- Original vendor source: `nyao_scalper.mq5`, byte-pinned, unmodified; BSD-3-Clause, Elriz Wiraswara.
- No live trading authorized. Do not attach to a real-money chart.

## Actual evidence and limits

The last owner-machine three-month historical test (Aug–Oct 2026, XAUUSD@ M5, USD 3,000, 1:100) reported +$113.34, 202 trades, PF 1.08 and equity drawdown 9.82%. Native original/corrected parity was reported. This is weak evidence of profitability, not a live recommendation. Invalid tick-metadata failure has not been directly reproduced natively. Earlier monthly-reset studies and the ER0.15 experiment do not establish sustained returns.

Next research: use the existing tester engine for a continuous-capital baseline on reliable real ticks. Only investigate a specific, evidence-supported strategy weakness; change one logical variable and compare on separate chronological data. No new platform, modules, indicators or optimization suite without a demonstrated need. Reject a candidate if evidence is insufficient.

## Archive

The complete previous tree, historical reports, alternative strategies, and discontinued robustness suite remain recoverable on [archive/pre-simplification-20261129](https://github.com/alfrotan-glitch/Trader/tree/archive/pre-simplification-20261129). Active code and safety regression tests are intentionally retained where required by the proven tester. See the archive for earlier research context; it is not the active workflow.
