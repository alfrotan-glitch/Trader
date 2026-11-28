@echo off
setlocal EnableExtensions
cd /d "%~dp0"
echo ===============================================================
echo    TRADER - ONE-CLICK VALIDATION (TESTER-ONLY, HISTORICAL)
echo    Detect ^> verify ^> compile ^> Strategy Tester matrix ^> ZIP
echo ===============================================================
echo REAL TRADING IS NOT ENABLED. No charts are attached and no orders are sent.
echo The whole validation writes one file: TRADER_VALIDATION_RESULTS.zip
echo.
where py >nul 2>&1
if errorlevel 1 (
    echo STOP: Python launcher not found. Install Python 3 and try again.
    exit /b 2
)
py -3 "%~dp0tools\run_tester.py" %*
set "EXITCODE=%ERRORLEVEL%"
echo.
if "%EXITCODE%"=="0" (
    echo PASS: Validation complete. Upload TRADER_VALIDATION_RESULTS.zip.
) else (
    echo ATTENTION: Validation did not fully complete - status %EXITCODE%.
    echo A diagnostic ZIP is still created - upload it to review the evidence.
)
echo.
exit /b %EXITCODE%
