@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
set "PYTHONIOENCODING=utf-8"
set "PY=python"
if defined FLYPY_PY set "PY=%FLYPY_PY%"
"%PY%" "%~dp0flypy_setup.py"
if errorlevel 1 (
  echo.
  echo [ERROR] setup failed. Make sure Python 3 is installed and on PATH.
  pause
)
endlocal
