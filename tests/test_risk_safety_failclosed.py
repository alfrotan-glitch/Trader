"""A/B isolation contract for the risk-sizing fail-closed safety fix.

Proves source equivalence EXCEPT the intended single fail-closed gate.
This is NOT a MetaEditor compilation or trading-profit test.
"""
from __future__ import annotations

import hashlib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "nyao_scalper.mq5"
VARIANT = ROOT / "research" / "risk_safety" / "nyao_scalper_failclosed.mq5"
PRESET = ROOT / "research" / "risk_safety" / "Trader_RISK_SAFETY_DEFAULT.set"
UPSTREAM_SHA = "91ea11b70553fa413af9712745052fd192039e0627d8f7c3a34e066b80a1c837"

# The exact inserted block (comment + gate) that REPLACED the upstream fail-open line.
# Substituting the original line back must restore the upstream file exactly.
ORIGINAL_LINE = "    if(sized < 0) return true;                                           // can't judge - keep the lot\n"
GATE_BLOCK = """    // RISK-SAFETY FIX (fail-closed): when the symbol's tick metadata is not ready (tick value /
    // tick size / point unavailable) RiskSizedLot returns -1, i.e. the account's per-trade risk
    // cannot be judged. The original code returned true here and traded the unsized BaseLotSize,
    // silently breaching RiskPerTradePct. Refuse the entry instead: a trade that cannot be sized
    // to the configured risk is not a trade. This is a safety gate only - with valid metadata the
    // sizing and every other path are byte-for-byte the original behavior.
    if(sized < 0)
    {
        LogPrint("[RISK SIZING] Entry skipped: symbol tick metadata not ready (tick value / tick size / point) - "
                 "cannot size the lot to RiskPerTradePct ", DoubleToString(RiskPerTradePct, 2), "%; no unsized entry");
        return false;
    }
"""


class TestRiskSafetyFailClosed(unittest.TestCase):
    def test_main_nyao_is_still_the_exact_upstream_file(self):
        self.assertEqual(
            hashlib.sha256(BASE.read_bytes()).hexdigest(),
            UPSTREAM_SHA,
        )

    def test_variant_differs_from_upstream_by_exactly_the_gate(self):
        base = BASE.read_text(encoding="utf-8")
        variant = VARIANT.read_text(encoding="utf-8")
        self.assertEqual(variant.count(GATE_BLOCK), 1)
        # The gate REPLACED the upstream fail-open line: substituting that line back
        # restores the upstream source exactly.
        self.assertEqual(variant.replace(GATE_BLOCK, ORIGINAL_LINE), base)

    def test_original_still_contains_the_fail_open(self):
        base = BASE.read_text(encoding="utf-8")
        # The upstream fail-open line must be present and NOT replaced in the original.
        self.assertIn("if(sized < 0) return true;                                           // can't judge - keep the lot", base)

    def test_gate_refuses_instead_of_trading_unsized(self):
        variant = VARIANT.read_text(encoding="utf-8")
        start = variant.index("bool ApplyRiskSizing(double &lot, double slPoints)")
        end = variant.index("\n// True if an SL this many points", start)
        body = variant[start:end]
        # On the missing-metadata path (-1) it must refuse (return false) and log.
        self.assertIn("if(sized < 0)", body)
        self.assertIn("[RISK SIZING] Entry skipped: symbol tick metadata not ready", body)
        self.assertIn("return false;", body)
        # The fail-open "return true" must be gone from the missing-metadata branch.
        self.assertNotIn("if(sized < 0) return true;", body)
        # The gate is checked BEFORE any sizing assignment / proceed.
        self.assertLess(body.index("if(sized < 0)"), body.index("if(sized == 0)"))

    def test_gate_only_active_when_risk_sizing_applies(self):
        variant = VARIANT.read_text(encoding="utf-8")
        start = variant.index("bool ApplyRiskSizing(double &lot, double slPoints)")
        end = variant.index("\n// True if an SL this many points", start)
        body = variant[start:end]
        # The early-out for "sizing not applicable" is untouched, so fixed-lot
        # profiles (RiskPerTradePct = 0) still take the original path.
        self.assertIn("if(slPoints <= 0 || !RiskSizingApplies()) return true;", body)

    def test_preset_is_the_shipped_default_profile(self):
        shipped = (ROOT / "settings" / "xauusd-default.set").read_bytes()
        self.assertEqual(PRESET.read_bytes(), shipped)
        text = PRESET.read_text(encoding="utf-8")
        # Risk sizing is active, so the gate is reachable on this profile.
        self.assertIn("RiskPerTradePct=1.25", text)
        self.assertIn("EnableHedgeChain=false", text)

    def test_installer_is_fail_closed(self):
        launcher = (ROOT / "INSTALL_RISK_SAFETY.bat").read_text(encoding="utf-8")
        install = (ROOT / "tools" / "install_risk_safety.ps1").read_text(encoding="utf-8")
        self.assertIn("install_risk_safety.ps1", launcher)
        self.assertIn("[switch]$VerifyOnly", install)
        self.assertIn("Assert-Hash $variant 'variant'", install)
        self.assertIn("Assert-Hash $original 'original'", install)
        self.assertIn("metaeditor64.exe", install)
        self.assertIn("Start-Process -FilePath $terminal.Editor", install)
        self.assertNotIn("Start-Process -FilePath $terminal.Terminal", install)
        self.assertNotIn("OrderSend(", install)
        self.assertNotIn("EnableAlgoTrading", install)
        self.assertNotIn("Stop-Process", install)
        self.assertNotIn("-LaunchTester", launcher)

    def test_installer_requires_zero_errors_zero_warnings_fresh_ex5_and_receipt(self):
        # Action 2: the installer must explicitly gate on all four conditions.
        install = (ROOT / "tools" / "install_risk_safety.ps1").read_text(encoding="utf-8")
        # Zero errors and zero warnings are parsed from the compile log and enforced.
        self.assertIn("$errorCount = [int]$errorMatch.Groups[1].Value", install)
        self.assertIn("$warningCount = [int]$warningMatch.Groups[1].Value", install)
        self.assertIn("[regex]::Match($logText, '(?im)\\b(\\d+)\\s+errors?\\b')", install)
        self.assertIn("[regex]::Match($logText, '(?im)\\b(\\d+)\\s+warnings?\\b')", install)
        self.assertIn("$errorCount -ne 0 -or $warningCount -ne 0", install)
        # Fresh EX5 (written during this run) is required.
        self.assertIn("$ex5Fresh", install)
        self.assertIn("fresh_ex5=", install)
        # A valid compilation receipt is written and validated before success.
        self.assertIn("receipt.json", install)
        self.assertIn("SAFETY_FIX_COMPILED_NOT_BACKTESTED_NOT_LIVE_APPROVED", install)
        self.assertIn("$receiptOk", install)
        self.assertIn("Valid compilation receipt written", install)

    def test_installer_fails_closed_on_missing_empty_or_unparseable_log(self):
        # Action 1: missing / empty / unparseable compile logs must fail closed, not pass.
        install = (ROOT / "tools" / "install_risk_safety.ps1").read_text(encoding="utf-8")
        # Missing log -> throw.
        self.assertIn("compilation log is MISSING", install)
        # Empty log -> throw.
        self.assertIn("compilation log is EMPTY", install)
        # Unparseable log (no error count reported) -> throw.
        self.assertIn("does not report an error count", install)
        self.assertIn("does not report a warning count", install)
        # The error/warning counts must be taken from an explicit match (not defaulted to 0).
        self.assertIn("$errorMatch = [regex]::Match", install)
        self.assertIn("$warningMatch = [regex]::Match", install)
        self.assertIn("-not $errorMatch.Success", install)
        self.assertIn("-not $warningMatch.Success", install)

    def test_installer_receipt_matches_actual_artifacts(self):
        # Action 1: the receipt is built from the ACTUAL artifact hashes and cross-checked
        # against the files on disk, not from pre-captured values alone.
        install = (ROOT / "tools" / "install_risk_safety.ps1").read_text(encoding="utf-8")
        self.assertIn("$actualSourceHash = (Get-FileHash -LiteralPath $target", install)
        self.assertIn("$actualEx5Hash = (Get-FileHash -LiteralPath $binary", install)
        self.assertIn("source_sha256 = $actualSourceHash", install)
        self.assertIn("ex5_sha256 = $actualEx5Hash", install)
        # Cross-check: receipt values must equal the actual hashes and parsed counts.
        self.assertIn("[string]$readBack.source_sha256 -eq $actualSourceHash", install)
        self.assertIn("[string]$readBack.ex5_sha256 -eq $actualEx5Hash", install)
        self.assertIn("[int]$readBack.errors -eq $errorCount", install)
        self.assertIn("[int]$readBack.warnings -eq $warningCount", install)
        self.assertIn("[bool]$readBack.ex5_fresh -eq $ex5Fresh", install)
        # The compile log's actual hash and freshness are receipt fields too, cross-checked.
        self.assertIn("$actualLogHash = (Get-FileHash -LiteralPath $compileLog", install)
        self.assertIn("log_fresh = $logFresh", install)
        self.assertIn("log_sha256 = $actualLogHash", install)
        self.assertIn("[bool]$readBack.log_fresh -eq $logFresh", install)
        self.assertIn("[string]$readBack.log_sha256 -eq $actualLogHash", install)
        self.assertIn("does not match the actual artifacts", install)

    def test_installer_requires_fresh_log_from_current_compilation(self):
        # Action 1: the compile log must be written during THIS MetaEditor compilation.
        # A stale log left from an earlier run is stale evidence and must fail closed.
        install = (ROOT / "tools" / "install_risk_safety.ps1").read_text(encoding="utf-8")
        self.assertIn("$logFresh", install)
        self.assertIn("fresh_log=", install)
        self.assertIn("-not $logFresh", install)
        self.assertIn("fresh_log=" + '" + $logFresh', install)
        # Log freshness is checked with the same compile-window tolerance as the EX5.
        self.assertIn("LastWriteTime -ge $compileStart.AddSeconds(-3)", install)

    def test_installer_accepts_clean_compile_with_metaeditor_exit_code_1(self):
        # Native defect: MetaEditor returns exit code 1 for a clean single-file compile
        # (its CLI exit code counts files compiled successfully, not errors). The installer
        # must record the exit code as informational and decide from the explicit compilation
        # evidence (0 errors / 0 warnings / fresh log / fresh EX5) instead of rejecting on it.
        install = (ROOT / "tools" / "install_risk_safety.ps1").read_text(encoding="utf-8")
        self.assertNotIn("$process.ExitCode -ne 0", install)
        self.assertIn("$exitCode = $process.ExitCode", install)
        self.assertIn("MetaEditor exit code (informational):", install)
        # The exit code is recorded in the receipt and cross-checked against the process result.
        self.assertIn("metaeditor_exit_code = $exitCode", install)
        self.assertIn("'metaeditor_exit_code'", install)
        self.assertIn("[int]$readBack.metaeditor_exit_code -eq $exitCode", install)
        # All fail-closed evidence gates remain in force.
        self.assertIn("$errorCount -ne 0 -or $warningCount -ne 0", install)
        self.assertIn("-not $logFresh -or -not $ex5Fresh", install)

    def test_variant_does_not_alter_any_other_trading_logic(self):
        # The only structural change is the gate: no new indicators, entries,
        # exits or sizing formulas were introduced.
        variant = VARIANT.read_text(encoding="utf-8")
        for required in (
            "double RiskSizedLot(double slPoints, double &lossAtMinLot, double &riskMoney)",
            "bool RiskSizingApplies()",
            "if(sized == 0)",
            "if(lossAtMinLot > riskMoney) NoteRiskAboveBudget(lossAtMinLot, riskMoney);",
            "lot = sized;",
            "return true;",
        ):
            self.assertIn(required, variant)


class TestRiskSizingAbstentionMatrix(unittest.TestCase):
    """Action 6: the single corrected branch must NOT be assumed to resolve every
    risk-sizing failure. Every risk-sizing failure path must abstain (skip the
    entry) rather than trade. This verifies the complete abstention matrix exists
    in the corrected variant."""

    def setUp(self):
        self.variant = VARIANT.read_text(encoding="utf-8")

    def _open_position_body(self):
        start = self.variant.index("// Open Position\nvoid OpenPosition(")
        end = self.variant.index("bool orderResult = OrderSend(request, result);", start)
        return self.variant[start:end]

    def test_metadata_missing_abstains(self):
        # The corrected branch: tick metadata not ready -> refuse, never trade unsized.
        body = self.variant[self.variant.index("bool ApplyRiskSizing(double &lot, double slPoints)"):
                            self.variant.index("\n// True if an SL this many points", 0)]
        self.assertIn("if(sized < 0)", body)
        self.assertIn("return false;", body)
        self.assertNotIn("if(sized < 0) return true;", body)

    def test_min_lot_exceeds_cap_abstains(self):
        # sized == 0: even the minimum lot would lose more than MaxRiskPerTradePct.
        body = self.variant[self.variant.index("bool ApplyRiskSizing(double &lot, double slPoints)"):
                            self.variant.index("\n// True if an SL this many points", 0)]
        self.assertIn("if(sized == 0)", body)
        # ... and it returns false (abstain), with a logged reason.
        self.assertIn("WarnRiskBlocksEntries(lossAtMinLot, riskMoney);", body)
        self.assertIn("return false;", body)

    def test_insufficient_capital_abstains(self):
        # The min-lot-too-big case is the insufficient-capital path: RiskSizedLot
        # returns 0 when minLot loss > equity * MaxRiskPerTradePct.
        rsl = self.variant[self.variant.index("double RiskSizedLot(double slPoints"):
                           self.variant.index("// The highest % one trade may lose", 0)]
        self.assertIn("return (lossAtMinLot <= AccountInfoDouble(ACCOUNT_EQUITY) * MaxRiskPerTradePct / 100.0 + 1e-9) ? minLot : 0;", rsl)

    def test_invalid_stop_distance_abstains(self):
        # After sizing, an SL inside spread + stop level must skip the entry.
        body = self._open_position_body()
        self.assertIn("if(slPoints > 0 && !IsStopDistanceValid(slPoints))", body)
        self.assertIn("[ENTRY SKIPPED] SL distance", body)
        self.assertIn("LockOrderSend(false);", body)

    def test_sl_unavailable_abstains(self):
        # No computable SL distance with a stop enabled -> no entry.
        body = self._open_position_body()
        self.assertIn("if(slPoints <= 0 && (EnableStopLoss || EnableRiskReward))", body)
        self.assertIn("[ENTRY SKIPPED] SL distance unavailable", body)

    def test_all_abstentions_precede_order_send(self):
        # Every abstention path must return BEFORE OrderSend is reached.
        body = self._open_position_body()
        order_send_at = len(body)  # OrderSend is the boundary (excluded from body)
        for gate in (
            "if(slPoints <= 0 && (EnableStopLoss || EnableRiskReward))",
            "if(!ApplyRiskSizing(currentLot, slPoints * (1 + cpSkips)))",
            "if(slPoints > 0 && !IsStopDistanceValid(slPoints))",
        ):
            self.assertIn(gate, body)
            self.assertLess(body.index(gate), order_send_at)

    def test_fail_closed_gate_also_present_in_limit_entry_path(self):
        # The limit-entry path must use the same sized sizing call, so the gate
        # covers pending-limit entries too (not only market entries).
        start = self.variant.index("void PlaceLimitEntry(")
        end = self.variant.index("if(OrderSend(request, result)", start)
        limit = self.variant[start:end]
        self.assertIn("if(!ApplyRiskSizing(currentLot, slPts * (1 + cpSkips)))", limit)
        self.assertIn("LockOrderSend(false);", limit)


class TestConservativeRiskProfile(unittest.TestCase):
    """Action 3: the conservative profile bounds total simultaneous exposure.
    It must differ from the shipped default ONLY in the two risk-limit inputs."""

    DEFAULT = ROOT / "settings" / "xauusd-default.set"
    CONSERVATIVE = ROOT / "settings" / "xauusd-conservative.set"

    def _inputs(self, path):
        import re
        raw = path.read_text(encoding="utf-8-sig")
        return dict(re.findall(r"(?m)^([A-Za-z_]\w*)=([^\r\n]*)\r?$", raw))

    def test_only_two_risk_limits_changed(self):
        a, b = self._inputs(self.DEFAULT), self._inputs(self.CONSERVATIVE)
        self.assertEqual(len(a), 172)
        self.assertEqual(set(a), set(b))
        changed = {k: (a[k], b[k]) for k in a if a[k] != b[k]}
        self.assertEqual(changed, {
            "MaxOpenOrders": ("2", "1"),
            "MaxRiskPerTradePct": ("5.0", "2.0"),
        })

    def test_conservative_bounds_worst_case_exposure(self):
        # One position at a time, 2% cap -> worst-case simultaneous exposure 2%.
        b = self._inputs(self.CONSERVATIVE)
        self.assertEqual(b["MaxOpenOrders"], "1")
        self.assertEqual(b["MaxRiskPerTradePct"], "2.0")
        # Target risk and the fail-closed abstention logic are unchanged.
        self.assertEqual(b["RiskPerTradePct"], "1.25")
        self.assertEqual(b["EnableHedgeChain"], "false")

    def test_conservative_keeps_abstention_paths(self):
        # The conservative profile still relies on the same risk-sizing abstention:
        # a minimum lot that exceeds the cap must block the entry, never force a trade.
        b = self._inputs(self.CONSERVATIVE)
        self.assertEqual(b["BaseLotSize"], "0.01")
        self.assertEqual(b["MaxLotSize"], "0.05")
        self.assertEqual(b["SLInputType"], "2")
        self.assertEqual(b["SLValue"], "20000")


if __name__ == "__main__":
    unittest.main()
