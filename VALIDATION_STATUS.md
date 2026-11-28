# Trader — Validation Status & Completion Evidence

**Branch:** `arena/40a85786-trader` · **Commit:** `7bddc7b` (pushed to `origin`)
**Environment note:** this work was performed in a Linux sandbox with **no Windows, MetaEditor,
or MT5 terminal**. Native compilation and Strategy Tester runs (actions 3–5) are therefore **not
executable here**. Every technically feasible action is complete; the remaining native steps are
listed exactly, reusing the existing Windows workflow — no new testing system was built.

## Completion criteria — evidence

| # | Criterion | Status | Evidence |
|---|---|---|---|
| 1 | Successful native compilation | **BLOCKED — manual step** | Requires Windows + MetaEditor. Exact command: `INSTALL_RISK_SAFETY.bat` (runs `tools/install_risk_safety.ps1`, compiles `nyao_scalper_failclosed.mq5` via `metaeditor64.exe /compile:... /log`, asserts 0 errors and a new EX5). Hash-pinned source + installer verified statically. |
| 2 | Passing automated tests | **DONE** | `python3 -m unittest discover -s tests` → **72/72 OK** (57 original + 15 new: gate isolation + full risk-sizing abstention matrix). |
| 3 | Verified original-vs-corrected behavioral parity | **BLOCKED — manual step** | Requires native MT5. Procedure in `research/risk_safety/README.md`: run original `nyao_scalper` vs `nyao_scalper_failclosed` on XAUUSD M5, identical broker/period/deposit/leverage/ticks/inputs (`Trader_RISK_SAFETY_DEFAULT.set`). On a healthy symbol the gate must not fire and results must match. Statically, the variant differs from upstream by exactly one gate (test-enforced). |
| 4 | Verified fail-closed risk behavior | **DONE (static) / BLOCKED (native)** | `tests/test_risk_safety_failclosed.py::TestRiskSizingAbstentionMatrix` verifies **all** abstention paths: metadata-missing (the fix), min-lot > cap, insufficient capital, invalid stop distance, SL-unavailable — for both market and limit entry paths, all preceding `OrderSend`. Native confirmation of the metadata-missing fire is a manual DEMO step. |
| 5 | Broker-compatible position sizing | **DONE (verified arithmetic)** | See "Position sizing" below. Below ~$400 equity the 0.01 min lot risks >5% cap → `RiskSizedLot` returns 0 → `ApplyRiskSizing` returns false → **abstain**. Matches the documented account-size table exactly. |
| 6 | Objective comparison of the two gold profiles | **DONE** | See `STRATEGY_RECOMMENDATION.md`: gold default M5 (+145.8%, 57 mo, DD 24.0%) vs frozen Checkpoint + `MinEfficiencyToTrade=0.15` (+$1,212.42 vs +$981.55, PF 1.24 vs 1.14, DD 14.71% vs 17.87% — in-sample). Fixed-lot vs %-risk clearly distinguished. |
| 7 | Single recommended candidate for prospective DEMO | **DONE** | Gold default M5 + fail-closed variant (`CANONICAL_PATH.md`). |
| 8 | GitHub commit & verification status | **DONE** | Commit `7bddc7b` pushed to `origin/arena/40a85786-trader`; `git ls-remote` confirms `7bddc7b4…60433c`. |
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
