# Install and compile the isolated, single-safety-fix risk-sizing variant.
# Installs files only. Never launches MT5, attaches to charts or sends broker orders.
[CmdletBinding()]
param(
    [string]$TerminalPath = '',
    [string]$DataFolder = '',
    [switch]$VerifyOnly
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$researchDir = Join-Path $repo 'research\risk_safety'
$variant = Join-Path $researchDir 'nyao_scalper_failclosed.mq5'
$preset = Join-Path $researchDir 'Trader_RISK_SAFETY_DEFAULT.set'
$original = Join-Path $repo 'nyao_scalper.mq5'
$known = @{
    variant = @('b6cc33dde1093621e0ed6b7fb45d28dc875e898ba790980e50bcbb3841e6e55d','99633011f68e03232d8fb1321e61b4f12d2f93905d389f23cf4768cb14b60c12')
    preset = @('d9efe2aeac85f65f280d7c9218c4a2af7572a5f6da79abfd4fb61bd3596f6858','9978e2930a05ce62dac63954c5bc24ce894041be6b195efce46bed8619b1c4aa')
    original = @('91ea11b70553fa413af9712745052fd192039e0627d8f7c3a34e066b80a1c837','f4d5a57075745d8dd41297e3b252b31bbc08996f2eec727c898c2165e3cc9e3b')
}
function Assert-Hash([string]$path, [string]$kind) {
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { throw ("Missing " + $kind + ": " + $path) }
    $hash = (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($hash -notin $known[$kind]) { throw ("Research source integrity check failed for " + $kind + ": " + $hash) }
    return $hash
}
function Canonical([string]$p) { return ([System.IO.Path]::GetFullPath($p)).TrimEnd('\','/').ToLowerInvariant() }
function Find-Terminal {
    $root = Join-Path $env:APPDATA 'MetaQuotes\Terminal'
    $found = @()
    if (Test-Path -LiteralPath $root -PathType Container) {
        foreach ($dir in @(Get-ChildItem -LiteralPath $root -Directory)) {
            $originFile = Join-Path $dir.FullName 'origin.txt'
            if (-not (Test-Path -LiteralPath $originFile -PathType Leaf)) { continue }
            $line = (Get-Content -LiteralPath $originFile -ErrorAction Stop | Select-Object -First 1)
            if ([string]::IsNullOrWhiteSpace($line)) { continue }
            $path = $line.Trim().Trim('"')
            if ($path -notmatch '(?i)terminal64\.exe$') { $path = Join-Path $path 'terminal64.exe' }
            $editor = Join-Path (Split-Path -Parent $path) 'metaeditor64.exe'
            if ((Test-Path -LiteralPath $path -PathType Leaf) -and (Test-Path -LiteralPath $editor -PathType Leaf)) {
                $found += [pscustomobject]@{ Terminal = $path; Editor = $editor; Data = $dir.FullName }
            }
        }
    }
    if ($DataFolder -ne '') {
        $wantedData = Canonical $DataFolder
        $found = @($found | Where-Object { (Canonical $_.Data) -eq $wantedData })
    }
    if ($TerminalPath -ne '') {
        $wantedTerminal = $TerminalPath
        if (Test-Path -LiteralPath $wantedTerminal -PathType Container) {
            $wantedTerminal = Join-Path $wantedTerminal 'terminal64.exe'
        }
        $wantedTerminal = Canonical $wantedTerminal
        $found = @($found | Where-Object { (Canonical $_.Terminal) -eq $wantedTerminal })
    }
    $found = @($found | Sort-Object Data -Unique)
    if ($found.Count -ne 1) {
        foreach ($item in $found) { Write-Host ('Terminal: ' + $item.Terminal + ' | data: ' + $item.Data) }
        throw 'MT5 installation is missing or ambiguous. Open DEMO MT5 once, or pass -DataFolder and -TerminalPath. No files changed.'
    }
    return $found[0]
}
try {
    Write-Host 'TRADER RISK-SIZING FAIL-CLOSED FIX: INSTALL + COMPILE ONLY.'
    Write-Host 'The original Nyao EA and its original preset are left untouched.'
    $variantHash = Assert-Hash $variant 'variant'
    $presetHash = Assert-Hash $preset 'preset'
    $originalHash = Assert-Hash $original 'original'
    Write-Host ('Verified fail-closed variant source: ' + $variantHash)
    Write-Host ('Verified default profile: ' + $presetHash)
    Write-Host ('Verified unchanged upstream: ' + $originalHash)
    if ($VerifyOnly) {
        Write-Host 'PASS: verified variant source, upstream source and profile without touching MT5.'
        exit 0
    }
    $terminal = Find-Terminal
    Write-Host ('MT5 executable: ' + $terminal.Terminal)
    Write-Host ('MT5 data folder: ' + $terminal.Data)
    $expertDir = Join-Path $terminal.Data 'MQL5\Experts\TraderResearch'
    $profileDir = Join-Path $terminal.Data 'MQL5\Profiles\Tester'
    $target = Join-Path $expertDir 'nyao_scalper_failclosed.mq5'
    $binary = Join-Path $expertDir 'nyao_scalper_failclosed.ex5'
    $profileTarget = Join-Path $profileDir 'Trader_RISK_SAFETY_DEFAULT.set'
    $runDir = Join-Path $repo ('local_runs\risk_safety\' + (Get-Date -Format 'yyyyMMdd_HHmmss_fff'))
    $backup = Join-Path $runDir 'backup'
    New-Item -ItemType Directory -Path $expertDir,$profileDir,$runDir -Force | Out-Null
    foreach ($old in @($target, $binary, $profileTarget)) {
        if (Test-Path -LiteralPath $old -PathType Leaf) {
            New-Item -ItemType Directory -Path $backup -Force | Out-Null
            Copy-Item -LiteralPath $old -Destination (Join-Path $backup ([IO.Path]::GetFileName($old))) -ErrorAction Stop
        }
    }
    Copy-Item -LiteralPath $variant -Destination $target -Force -ErrorAction Stop
    Copy-Item -LiteralPath $preset -Destination $profileTarget -Force -ErrorAction Stop
    if ((Get-FileHash $target -Algorithm SHA256).Hash.ToLowerInvariant() -ne $variantHash -or
        (Get-FileHash $profileTarget -Algorithm SHA256).Hash.ToLowerInvariant() -ne $presetHash) {
        throw 'Copied file fingerprint mismatch; compilation aborted.'
    }
    if (Test-Path -LiteralPath $binary -PathType Leaf) { Remove-Item -LiteralPath $binary -Force }
    $compileStart = Get-Date
    Write-Host 'Compiling fail-closed variant using installed MetaEditor...'
    $args = @('/compile:"' + $target + '"','/log')
    $process = Start-Process -FilePath $terminal.Editor -ArgumentList $args -Wait -PassThru
    $compileLog = [IO.Path]::ChangeExtension($target,'.log')
    $logText = if (Test-Path -LiteralPath $compileLog -PathType Leaf) {
        Get-Content -LiteralPath $compileLog -Raw
    } else { '' }
    if ($logText) { Copy-Item -LiteralPath $compileLog -Destination (Join-Path $runDir 'compile.log') -Force }
    # Action 2: require ZERO compilation errors, ZERO warnings, a FRESH EX5, and a valid receipt.
    $errorCount = 0
    if ($logText -match '(?im)\b(\d+)\s+errors?\b') { $errorCount = [int]$Matches[1] }
    $warningCount = 0
    if ($logText -match '(?im)\b(\d+)\s+warnings?\b') { $warningCount = [int]$Matches[1] }
    $ex5Fresh = (Test-Path -LiteralPath $binary -PathType Leaf) -and
                ((Get-Item -LiteralPath $binary).LastWriteTime -ge $compileStart.AddSeconds(-3))
    if ($process.ExitCode -ne 0 -or -not (Test-Path -LiteralPath $binary -PathType Leaf) -or
        $errorCount -ne 0 -or $warningCount -ne 0 -or -not $ex5Fresh) {
        throw ("MetaEditor compilation FAILED: exit=" + $process.ExitCode +
               ", errors=" + $errorCount + ", warnings=" + $warningCount +
               ", fresh_ex5=" + $ex5Fresh + ". Inspect " + (Join-Path $runDir 'compile.log'))
    }
    Write-Host ('Compilation clean: 0 errors, 0 warnings, fresh EX5 confirmed.')
    $receipt = [ordered]@{
        verdict = 'SAFETY_FIX_COMPILED_NOT_BACKTESTED_NOT_LIVE_APPROVED'
        source_sha256 = $variantHash
        ex5_sha256 = (Get-FileHash -LiteralPath $binary -Algorithm SHA256).Hash.ToLowerInvariant()
        preset_sha256 = $presetHash
        upstream_sha256 = $originalHash
        source_file = $target
        tester_profile = $profileTarget
        mt5_terminal = $terminal.Terminal
        broker_orders_submitted = $false
        errors = 0
        warnings = 0
        ex5_fresh = $true
    }
    $utf8 = New-Object System.Text.UTF8Encoding($false)
    [IO.File]::WriteAllText((Join-Path $runDir 'receipt.json'),($receipt | ConvertTo-Json -Depth 3),$utf8)
    # Validate the receipt is well-formed and carries the required fields before declaring success.
    $receiptPath = Join-Path $runDir 'receipt.json'
    $receiptOk = $false
    try {
        $readBack = Get-Content -LiteralPath $receiptPath -Raw | ConvertFrom-Json
        $required = @('verdict','source_sha256','ex5_sha256','preset_sha256','upstream_sha256','errors','warnings','ex5_fresh','broker_orders_submitted')
        $missing = @($required | Where-Object { -not (Get-Member -InputObject $readBack -Name $_ -ErrorAction SilentlyContinue) })
        $receiptOk = ($readBack.verdict -eq 'SAFETY_FIX_COMPILED_NOT_BACKTESTED_NOT_LIVE_APPROVED') -and ($missing.Count -eq 0)
    } catch { $receiptOk = $false }
    if (-not $receiptOk) { throw ('Compilation receipt is missing or invalid: ' + $receiptPath) }
    Write-Host ('Valid compilation receipt written: ' + $receiptPath)
    Write-Host ''
    Write-Host 'SUCCESS: fail-closed variant compiled separately. Original EA unchanged.'
    Write-Host ('Select Expert: TraderResearch\nyao_scalper_failclosed')
    Write-Host ('Load tester Inputs preset: ' + $profileTarget)
    Write-Host ('Receipt and compile log: ' + $runDir)
    Write-Host 'No terminal opened, no testing initiated and no broker orders sent.'
    exit 0
} catch {
    Write-Host ('SETUP STOPPED: ' + $_.Exception.Message) -ForegroundColor Red
    Write-Host 'No trading was enabled. Original EA stays unchanged.'
    exit 2
}
