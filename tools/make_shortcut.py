"""Puts a "SG Analyser Tomadi" shortcut on the Windows desktop (V10): app icon, no console window.

    .venv\\Scripts\\python.exe tools\\make_shortcut.py          (or double-click DESKTOP_SHORTCUT.bat)

The shortcut starts Tomadi.pyw with this folder's .venv\\Scripts\\pythonw.exe. Run it again after moving
or renaming the folder. Paths are handed to PowerShell through environment variables, so spaces and
accents in the folder name (e.g. "Création code") are kept intact.
"""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAME = 'SG Analyser Tomadi'

PS = r"""
$desk = [Environment]::GetFolderPath('Desktop')
$s = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $desk ($env:TOMADI_NAME + '.lnk')))
$s.TargetPath = $env:TOMADI_PYTHONW
$s.Arguments = '"' + $env:TOMADI_SCRIPT + '"'
$s.WorkingDirectory = $env:TOMADI_ROOT
$s.IconLocation = $env:TOMADI_ICON + ',0'
$s.Description = 'SG Analyser Tomadi | XULAB'
$s.Save()
Write-Output (Join-Path $desk ($env:TOMADI_NAME + '.lnk'))
"""


def main():
    if os.name != 'nt':
        sys.exit('Desktop shortcuts are created on Windows only.')
    pythonw = ROOT / '.venv' / 'Scripts' / 'pythonw.exe'
    if not pythonw.is_file():
        sys.exit('No .venv found: run INSTALL.bat first.')
    env = dict(os.environ, TOMADI_NAME=NAME, TOMADI_PYTHONW=str(pythonw), TOMADI_SCRIPT=str(ROOT / 'Tomadi.pyw'),
               TOMADI_ROOT=str(ROOT), TOMADI_ICON=str(ROOT / 'app_icon.ico'))
    r = subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command', PS],
                       env=env, capture_output=True, text=True)
    if r.returncode:
        sys.exit('Shortcut not created:\n' + r.stderr)
    print('Shortcut created:', r.stdout.strip())


if __name__ == '__main__':
    main()
