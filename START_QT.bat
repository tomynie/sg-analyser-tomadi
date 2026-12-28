@echo off
setlocal
cd /d "%~dp0"
rem V10: PySide6 interface (also the desktop icon). The classic interface is START.bat.
if not exist ".venv\Scripts\python.exe" (
 echo Python environment missing. Run INSTALL.bat first.
 pause
 exit /b 1
)
".venv\Scripts\python.exe" -c "import PySide6" >nul 2>&1
if errorlevel 1 (
 echo Installing PySide6 ^(about 100 MB, once^)...
 ".venv\Scripts\python.exe" -m pip install -r requirements-qt.txt
 if errorlevel 1 ( pause & exit /b 1 )
)
start "" ".venv\Scripts\pythonw.exe" sg_qt.py
