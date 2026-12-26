@echo off
chcp 65001 >nul
setlocal

rem ============================================================
rem  Flypy dict sync (PC <-> Phone) over WebDAV
rem    同步.bat                 默认执行 sync --remote
rem    同步.bat status          查看两端状态与差异
rem    同步.bat --dry-run       演练同步（只读云端，不落盘/不上传）
rem    同步.bat pull / push     单向同步
rem    同步.bat /quiet          计划任务静默模式（不 pause）
rem
rem  AI-generated helper script. See README.md.
rem  If Python is not the "python" on PATH, set FLYPY_PY or PY below.
rem ============================================================

cd /d "%~dp0"
set "PYTHONIOENCODING=utf-8"
set "PY=python"
if defined FLYPY_PY set "PY=%FLYPY_PY%"

set "QUIET=0"
set "ACTION="
set "EXTRA_ARGS="

:parse_args
if "%~1"=="" goto args_done
if /i "%~1"=="/quiet" (
    set "QUIET=1"
    shift
    goto parse_args
)
if /i "%~1"=="-q" (
    set "QUIET=1"
    shift
    goto parse_args
)
if "%ACTION%"=="" (
    if /i "%~1"=="sync" (set "ACTION=sync" & shift & goto parse_args)
    if /i "%~1"=="pull" (set "ACTION=pull" & shift & goto parse_args)
    if /i "%~1"=="push" (set "ACTION=push" & shift & goto parse_args)
    if /i "%~1"=="status" (set "ACTION=status" & shift & goto parse_args)
)
set "EXTRA_ARGS=%EXTRA_ARGS% %1"
shift
goto parse_args

:args_done
if "%ACTION%"=="" set "ACTION=sync"

set "LOGDIR=%~dp0_logs"
if not exist "%LOGDIR%" mkdir "%LOGDIR%"

set "TS="
for /f "usebackq delims=" %%i in (`powershell -NoProfile -Command "Get-Date -Format yyyyMMdd-HHmmss" 2^>nul`) do set "TS=%%i"
if "%TS%"=="" set "TS=latest"
set "LOG=%LOGDIR%\sync-%TS%.log"
set "REPORT=%LOGDIR%\last-report.txt"

if "%QUIET%"=="1" goto run

echo.
echo ======== Flypy Dict Sync (%ACTION%) ========
echo.

:run
"%PY%" "%~dp0flypy_sync.py" %ACTION% --remote --report "%REPORT%" %EXTRA_ARGS% >"%LOG%" 2>&1
set "RC=%ERRORLEVEL%"

rem 无论手动还是静默模式，都只保留最近 30 份日志
for /f "skip=30 delims=" %%f in ('dir /b /o-d "%LOGDIR%\sync-*.log" 2^>nul') do del "%LOGDIR%\%%f" >nul 2>&1

if "%QUIET%"=="0" (
    if "%RC%"=="0" (
        if exist "%REPORT%" (
            type "%REPORT%"
        ) else if exist "%LOG%" (
            type "%LOG%"
        )
        echo.
        echo [OK] %ACTION% done.
    ) else (
        if exist "%LOG%" type "%LOG%"
        echo.
        echo [FAIL] rc=%RC%, see "%LOG%"
    )
    echo.
    pause
)

endlocal & exit /b %RC%
