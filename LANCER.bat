@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" goto local
where python >nul 2>&1
if not errorlevel 1 (
 python -c "import tkinter,numpy,tifffile,scipy,skimage,PIL,xlsxwriter,matplotlib; assert __import__('sys').version_info >= (3,10)" >nul 2>&1
 if not errorlevel 1 goto global
)
echo Python environment missing. Run INSTALL.bat.
echo You can reuse your V3 folder containing .venv.
pause
exit /b 1
:local
".venv\Scripts\python.exe" sg_v4.py
if errorlevel 1 pause
exit /b
:global
python sg_v4.py
if errorlevel 1 pause
