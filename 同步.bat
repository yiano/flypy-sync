@echo off
chcp 65001 >nul
setlocal

rem ============================================================
rem  Flypy dict sync (PC <-> Phone) over WebDAV
rem    pull  = phone -> PC
rem    push  = PC -> phone
rem    sync  = both (default when double-clicked)
rem    scheduled task:  sync.bat /quiet
rem
rem  AI-generated helper script. See README.md.
rem  If Python is not the "python" on PATH, set PY below to its full path.
rem ============================================================

cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
set "PY=python"
if defined FLYPY_PY set "PY=%FLYPY_PY%"

set QUIET=0
if /i "%~1"=="/quiet" set QUIET=1
if /i "%~1"=="-q" set QUIET=1

set LOGDIR=%~dp0_logs
if not exist "%LOGDIR%" mkdir "%LOGDIR%"

for /f "usebackq delims=" %%i in (`powershell -NoProfile -Command "Get-Date -Format yyyyMMdd-HHmmss"`) do set TS=%%i
set LOG=%LOGDIR%\sync-%TS%.log

if "%QUIET%"=="1" goto run

echo.
echo ======== Flypy Dict Sync ========
echo.

:run
%PY% "%~dp0flypy_sync.py" sync --remote --report "%LOGDIR%\last-report.txt" >"%LOG%" 2>&1
set RC=%ERRORLEVEL%

if "%QUIET%"=="0" (
    type "%LOGDIR%\last-report.txt"
    echo.
    if "%RC%"=="0" (
        echo [OK] sync done.
    ) else (
        echo [FAIL] rc=%RC%, see %LOG%
    )
    echo.
    pause
) else (
    for /f "skip=30 delims=" %%f in ('dir /b /o-d "%LOGDIR%\sync-*.log" 2^>nul') do del "%LOGDIR%\%%f" >nul 2>&1
)

endlocal & exit /b %RC%
