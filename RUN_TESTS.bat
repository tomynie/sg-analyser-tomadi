@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Python environment missing. Run INSTALL.bat first.
  pause & exit /b 1
)
".venv\Scripts\python.exe" -c "import pytest" >nul 2>&1 || ".venv\Scripts\python.exe" -m pip install -r requirements-dev.txt
rem Fast suite by default; add --all for Excel, Fiji parity and full exports.
if /i "%~1"=="--all" (
  ".venv\Scripts\python.exe" -m pytest
) else (
  ".venv\Scripts\python.exe" -m pytest -m "not slow"
)
pause
