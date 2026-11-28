@echo off
setlocal EnableExtensions
cd /d "%~dp0"
echo ===============================================================
echo    TRADER - ONE-CLICK ROBUSTNESS RESEARCH (TESTER-ONLY)
echo    Registry ^> evidence audit ^> longitudinal ^> forensics
echo    ^> robustness ^> capital protection ^> gates ^> ZIP
echo ===============================================================
echo REAL TRADING IS NOT ENABLED. No charts are attached and no orders are sent.
echo The whole research run writes one file: TRADER_ROBUSTNESS_RESULTS.zip
echo.
where py >nul 2>&1
if errorlevel 1 (
    echo STOP: Python launcher not found. Install Python 3 and try again.
    exit /b 2
)
py -3 "%~dp0tools\robustness\runner.py" %*
set "EXITCODE=%ERRORLEVEL%"
echo.
if "%EXITCODE%"=="0" (
    echo RESEARCH COMPLETE. Upload TRADER_ROBUSTNESS_RESULTS.zip.
) else (
    echo ATTENTION: Research did not fully complete - status %EXITCODE%.
    echo A diagnostic ZIP is still created - upload it to review the evidence.
)
echo.
exit /b %EXITCODE%
