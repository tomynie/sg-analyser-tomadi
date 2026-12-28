@echo off
setlocal
cd /d "%~dp0"
rem Builds dist\SG_Analyser_Tomadi_V10_<date>_<commit>.zip to give Tomadi to someone else (see COMMENT_INSTALLER.txt).
if not exist ".venv\Scripts\python.exe" (
 echo Python environment missing. Run INSTALLER.bat first.
 pause
 exit /b 1
)
set "ANSWER=n"
set /p "ANSWER=Ajouter le modele Training HADI V1 dans le zip (1,2 Go de plus) ? [o/N] "
if /i "%ANSWER%"=="o" (
 ".venv\Scripts\python.exe" tools\make_package.py --with-hadi
) else (
 ".venv\Scripts\python.exe" tools\make_package.py
)
pause
