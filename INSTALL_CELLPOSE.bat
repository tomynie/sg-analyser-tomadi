@echo off
setlocal
cd /d "%~dp0"
rem V10 optional Cellpose module: installs Cellpose 4 and PyTorch (CPU) in this folders .venv only, about 1 GB.
rem The model itself (about 1 GB) is downloaded by Cellpose the first time cells are segmented.
if not exist ".venv\Scripts\python.exe" (
 echo Python environment missing. Run INSTALL.bat first.
 pause
 exit /b 1
)
".venv\Scripts\python.exe" -m pip install -r requirements-cellpose.txt
if errorlevel 1 ( pause & exit /b 1 )
".venv\Scripts\python.exe" -c "import sg_cellpose; print(sg_cellpose.available()[1])"
pause
