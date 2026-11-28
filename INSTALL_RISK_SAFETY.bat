@echo off
setlocal EnableExtensions
cd /d "%~dp0"
echo ============================================================
echo       TRADER - RISK-SIZING FAIL-CLOSED SAFETY FIX
echo       INSTALL AND COMPILE ONLY / NO TERMINAL LAUNCH
echo ============================================================
echo Original Nyao Scalper source and EA will NOT be modified.
echo This variant is a single safety gate; it is NOT a profit claim.
echo.
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\install_risk_safety.ps1" %*
set "CODE=%ERRORLEVEL%"
if not "%CODE%"=="0" (
    echo.
    echo STOP: installation failed; review diagnostics.
) else (
    echo.
    echo Compiled. Open DEMO MT5 MANUALLY for the parity check in research/risk_safety/README.md.
)
echo.
pause
exit /b %CODE%
