# Trader — Validation Status & Completion Evidence

**Branch:** `arena/40a85786-trader` · **Commit:** `7bddc7b` (pushed to `origin`)
**Environment note:** this work was performed in a Linux sandbox with **no Windows, MetaEditor,
or MT5 terminal**. Native compilation and Strategy Tester runs (actions 3–5) are therefore **not
executable here**. Every technically feasible action is complete; the remaining native steps are
listed exactly, reusing the existing Windows workflow — no new testing system was built.

## Static tests vs. runtime verification (action 4)

**This is a critical distinction.** What is verified here is **static source and arithmetic
integrity only** — it proves the code is correct and self-consistent, and that the risk-sizing
arithmetic is right. It does **NOT** prove runtime behavior.

- **Static (done here):** source hashes, the variant differs from upstream by exactly one gate, the
  full risk-sizing abstention matrix exists in code, the installer is fail-closed and requires
  0 errors / 0 warnings / a fresh compile log / a fresh EX5 / a valid receipt, and the
  position-sizing arithmetic matches the documented account-size table.
- **Runtime (NOT done here — requires native MT5):** that the EA actually compiles, that the gate
  fires on missing metadata, that healthy-symbol behavior matches the original, that stop fills and
  slippage behave as modeled, and that any forward DEMO is profitable. **No runtime risk path has
  been validated.** Static tests cannot certify MQL5 compilation, broker execution, or profit.

These two categories must not be conflated. A green test suite is necessary but not sufficient.

## Completion criteria — evidence

| # | Criterion | Status | Evidence |
|---|---|---|---|
| 1 | Successful native compilation | **BLOCKED — manual step** | Requires Windows + MetaEditor. Exact command: `INSTALL_RISK_SAFETY.bat` (runs `tools/install_risk_safety.ps1`, compiles `nyao_scalper_failclosed.mq5` via `metaeditor64.exe /compile:... /log`). The installer now explicitly requires **0 errors, 0 warnings, a fresh compile log, a fresh EX5, and a valid compilation receipt** before declaring success. MetaEditor's process exit code is recorded in the receipt as informational only (it counts files compiled successfully, so a clean single-file compile returns 1) and is never the verdict. Hash-pinned source + installer verified statically. |
| 2 | Passing automated tests | **DONE** | `python3 -m unittest discover -s tests` → **79/79 OK** (57 original + 22 new: gate isolation, full risk-sizing abstention matrix, installer zero-error/zero-warning/fresh-log/fresh-EX5/receipt, conservative profile). |
| 3 | Verified original-vs-corrected behavioral parity | **BLOCKED — manual step** | Requires native MT5. Procedure in `research/risk_safety/README.md`: run original `nyao_scalper` vs `nyao_scalper_failclosed` on XAUUSD M5, identical broker/period/deposit/leverage/ticks/inputs (`Trader_RISK_SAFETY_DEFAULT.set`). On a healthy symbol the gate must not fire and results must match. Statically, the variant differs from upstream by exactly one gate (test-enforced). |
| 4 | Verified fail-closed risk behavior | **DONE (static) / BLOCKED (native)** | `tests/test_risk_safety_failclosed.py::TestRiskSizingAbstentionMatrix` verifies **all** abstention paths: metadata-missing (the fix), min-lot > cap, insufficient capital, invalid stop distance, SL-unavailable — for both market and limit entry paths, all preceding `OrderSend`. **Runtime** confirmation of the metadata-missing fire is a manual DEMO step (not done here). |
| 5 | Broker-compatible position sizing | **DONE (verified arithmetic)** | See "Position sizing" below. Below ~$400 equity the 0.01 min lot risks >5% cap → `RiskSizedLot` returns 0 → `ApplyRiskSizing` returns false → **abstain**. Matches the documented account-size table exactly. |
| 6 | Objective comparison of the two gold profiles | **DONE** | See `STRATEGY_RECOMMENDATION.md`: gold default M5 (+145.8%, 57 mo, DD 24.0%) vs frozen Checkpoint + `MinEfficiencyToTrade=0.15` (+$1,212.42 vs +$981.55, PF 1.24 vs 1.14, DD 14.71% vs 17.87% — in-sample). Fixed-lot vs %-risk clearly distinguished. |
| 7 | Single recommended candidate for prospective DEMO | **DONE** | Gold default M5 + fail-closed variant (`CANONICAL_PATH.md`); conservative profile (`settings/xauusd-conservative.set`) as the bounded-exposure option. |
| 8 | GitHub commit & verification status | **DONE** | Commit pushed to `origin/arena/40a85786-trader`; `git ls-remote` confirms the branch HEAD. CI `verify.yml` now also covers the risk-safety installer (`-VerifyOnly`). |
| 9 | Remaining genuine blockers | **Listed below** | Native compile, parity A/B, fail-closed native fire, prospective DEMO, owner approval. |

## Position sizing (action 9 — broker min lot vs stop distance vs capital)

Gold default: SL = 20,000 pts; 0.01 lot loses **$20** at the stop (1% of $2,000).
`RiskPerTradePct=1.25`, `MaxRiskPerTradePct=5.0`, `MaxLotSize=0.05`.

| Equity | 0.01-lot risk | Sized lot | Action |
|---:|---:|---:|---|
| $100 | 20.00% | 0.00 | **ABSSTAIN** (min lot > 5% cap) |
| $200 | 10.00% | 0.00 | **ABSSTAIN** (min lot > 5% cap) |
| $400 | 5.00% | 0.01 | trade min lot at cap |
| $800 | 2.50% | 0.01 | trade |
| $1,600 | 1.25% | 0.01 | trade |
| $2,000 | 1.00% | 0.01 | trade (reports' account) |
| $4,000 | 0.50% | 0.03 | trade |
| $8,000+ | ≤0.25% | 0.05 | trade (capped) |

**Conclusion:** below ~$400 the minimum lot exceeds the 5% hard cap, so the robot **abstains rather
than forcing a trade**. The fail-closed gate adds the missing-metadata abstention on top. No change
to sizing logic was needed — the existing paths already abstain correctly.

### Conservative profile — bounded total exposure (action 3)

`settings/xauusd-conservative.set` is the default profile with **two** risk-limit inputs changed
(nothing else): `MaxOpenOrders` 2→1 and `MaxRiskPerTradePct` 5.0→2.0.

| Profile | Max positions | Per-trade cap | Worst-case simultaneous exposure |
|---|---:|---:|---:|
| Default | 2 | 5.0% | 2 × 5.0% = **10.0%** (only on a $400 account) |
| Conservative | 1 | 2.0% | 1 × 2.0% = **2.0%** |

On the reports' $2,000 account the normal per-trade risk is ~1% (0.01 lot at the $20 stop), so the
conservative profile keeps exposure near 1% with a single position. The robot still abstains when
the broker minimum lot would exceed the cap — the conservative profile never forces a trade. This is
a configuration, not a new strategy: the gold M5 edge, entries, exits and indicators are unchanged.

### When trading is impossible within the configured risk budget (action 3)

The robot **never increases risk to force a trade**. With a fixed $20 stop and the broker's
0.01 minimum lot, the 0.01-lot loss at the stop is **$20**. Trading is possible only when that
$20 loss is within the configured per-trade cap (`MaxRiskPerTradePct`). Otherwise `RiskSizedLot`
returns 0, `ApplyRiskSizing` returns false, and the entry is **skipped** — no trade.

| Account capital | Default cap 5.0% (min-lot loss $20) | Conservative cap 2.0% | Verdict |
|---:|---|---|---|
| < $400 | $20 > 5% cap -> **impossible** | $20 > 2% cap -> **impossible** | **No trades; abstain** |
| $400 - $999 | trades min lot at cap | $20 > 2% cap -> **impossible** | Default trades; conservative abstains |
| $1,000 - $1,999 | trades min lot (<=2.0%) | trades min lot (<=2.0%) | Both trade |
| >= $2,000 (reports' account) | trades at ~1% | trades at ~1% | Both trade comfortably |

**Bottom line:** below **$400** the minimum lot exceeds even the default 5% cap, so **trading is
impossible** for both profiles and the robot correctly abstains. Between $400 and ~$1,000 the
conservative 2% cap makes trading impossible while the default still trades — the conservative
profile deliberately abstains there rather than risking more than 2%. **The risk budget is never
raised to force a trade.** The owner's intended capital must therefore be at least ~$1,000 for the
conservative profile (or ~$400 for the default) to trade at all; below those floors the correct,
safe behavior is no trades.

## Two existing gold profiles (action 7 — objective comparison)

Both on XAUUSD M5, real ticks, fixed 0.01 lot, `$3,000`, checkpoint ON — the repository's own
frozen research presets. **Fixed-lot testing** (not %-risk):

| Profile | Trades | Net | PF | Max DD | Win rate |
|---|---:|---:|---:|---:|---:|
| Default (`MinEfficiencyToTrade=0.00`) | 940 | +$981.55 | 1.14 | 17.87% | 43.30% |
| Frozen Checkpoint + `ER=0.15` | 718 | +$1,212.42 | 1.24 | 14.71% | 42.48% |

The `ER=0.15` filter improved expectancy, PF, drawdown and concentration **in-sample** (threshold
selected after seeing 2026). It is **frozen, not promoted** — one prospective forward-dated DEMO is
required before any generalization claim. No parameters were tuned.

## Correction applied (action 8)

The **+229.8%** "Gold + USDJPY" figure is an **arithmetic sum of two independent sets of monthly
backtests** (the tester runs one EA at a time), **not** a verified shared-capital portfolio. No
single run compounded both EAs on one balance. `STRATEGY_RECOMMENDATION.md` now states this
explicitly and frames multi-chart use as a screening signal requiring a real shared-capital forward
test.

## Remaining genuine blockers (all manual, all reusing the existing Windows workflow)

1. **Native compile** — run `INSTALL_RISK_SAFETY.bat` on Windows; confirm 0 errors/warnings and a
   fresh `nyao_scalper_failclosed.ex5`.
2. **Behavioral parity A/B** — original vs corrected, XAUUSD M5, identical environment; confirm
   entries/exits/lots/count/P&L/DD match on a healthy symbol (gate must not fire).
3. **Fail-closed native fire** — confirm missing/invalid risk metadata blocks entries in the
   tester (the gate fires), and that min-lot/insufficient-capital/invalid-stop-distance paths abstain.
4. **Prospective DEMO** — the canonical candidate on a forward-dated, unseen DEMO window,
   pre-registered.
5. **Owner approval** — LIVE remains unauthorized until 1–4 pass and the owner explicitly approves.

No new strategies, indicators, ML, architecture, modules, dependencies, martingale, hedge-chain
activation, or live trading were introduced. The original vendor source and attribution are
preserved unchanged (SHA `91ea11b7…c837`).
