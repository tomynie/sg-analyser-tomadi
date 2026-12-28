@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
 echo Python environment missing. Run INSTALL.bat first.
 pause
 exit /b 1
)
".venv\Scripts\python.exe" tools\make_shortcut.py
pause
