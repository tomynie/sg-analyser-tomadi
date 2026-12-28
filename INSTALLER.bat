@echo off
setlocal
cd /d "%~dp0"
title Installation SG Analyser Tomadi
rem V10.2: one double-click installs everything in this folder only (.venv): the analysis, the new interface (PySide6),
rem Cellpose (optional, about 1 GB) and the desktop icon. Run it again at any time: it only adds what is missing.
echo ============================================================
echo   SG Analyser Tomadi - installation (XULAB)
echo ============================================================
echo.
if exist ".venv\Scripts\python.exe" goto install
echo [1/5] Recherche de Python 3.10 a 3.12...
call :try py -3.11
if not errorlevel 1 goto install
call :try py -3.12
if not errorlevel 1 goto install
call :try py -3.10
if not errorlevel 1 goto install
call :try python
if not errorlevel 1 goto install
call :try py -3
if not errorlevel 1 goto install
echo.
echo Python 3.10, 3.11 ou 3.12 est introuvable sur ce PC.
echo Installe Python 3.11 depuis https://www.python.org/downloads/
echo   - coche "Add python.exe to PATH" sur le premier ecran ;
echo   - puis relance INSTALLER.bat.
goto fail

:install
echo [2/5] Analyse et nouvelle interface (environ 300 Mo, une seule fois)...
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul 2>&1
".venv\Scripts\python.exe" -m pip install -r requirements.txt -r requirements-qt.txt
if errorlevel 1 goto fail
".venv\Scripts\python.exe" -c "import tkinter,numpy,tifffile,scipy,skimage,PIL,xlsxwriter,matplotlib,PySide6"
if errorlevel 1 goto fail
echo.
echo [3/5] Cellpose (segmentation des cellules, environ 1 Go).
".venv\Scripts\python.exe" -c "import cellpose" >nul 2>&1
if not errorlevel 1 (
 echo       Deja installe.
 goto models
)
set "ANSWER=O"
set /p "ANSWER=      Installer Cellpose maintenant ? [O/n] "
if /i "%ANSWER%"=="n" (
 echo       Ignore. Pour plus tard : relance INSTALLER.bat.
 goto models
)
".venv\Scripts\python.exe" -m pip install -r requirements-cellpose.txt
if errorlevel 1 goto fail

:models
echo.
echo [4/5] Modele Training HADI V1...
".venv\Scripts\python.exe" -c "import sg_cellpose as c; p=c.find_hadi(); print('      Trouve : '+str(p) if p else '      Absent : copie le fichier cp4_20261207_172719 (1,2 Go) dans le dossier models, a cote de INSTALLER.bat.')"
echo.
echo [5/5] Icone sur le Bureau...
".venv\Scripts\python.exe" tools\make_shortcut.py
echo.
echo ============================================================
echo   Installation terminee. Double-clique sur l'icone
echo   "SG Analyser Tomadi" du Bureau.
echo ============================================================
pause
exit /b 0

:try
%* -c "import sys; assert (3,10) <= sys.version_info[:2] <= (3,12)" >nul 2>&1
if errorlevel 1 exit /b 1
echo       Python trouve : %*
%* -m venv .venv
if errorlevel 1 exit /b 1
exit /b 0

:fail
echo.
echo L'installation a echoue. Fais une capture de cette fenetre et envoie-la.
pause
exit /b 1
