"""Windowless launcher of SG Analyser Tomadi (desktop shortcut, V10): no black console window. Starts the PySide6
interface (sg_qt); the classic Tk one (START.bat) is used only if PySide6 is missing.

Started with pythonw.exe, so a start-up error would be invisible: it is shown in a message box and
written to Tomadi_launch_error.txt next to this file.
"""
import os
import sys
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
os.chdir(HERE)
sys.path.insert(0, str(HERE))

if os.name == 'nt':
    try:   # own taskbar entry with the app icon, instead of being grouped under Python
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('XULAB.SGAnalyserTomadi')
    except Exception:
        pass


def has_qt():
    """The PySide6 interface is the default (V10); without PySide6 the classic Tk one starts instead."""
    try:
        import PySide6  # noqa: F401
        return True
    except ImportError:
        return False


try:
    if has_qt():
        from PySide6 import QtWidgets
        qapp = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)
        splash = None
        try:                      # loading screen: never a reason not to start
            import sg_splash
            splash = sg_splash.Splash(qapp).start()
            splash.step('Loading scientific libraries…', 20)
            import numpy, scipy.ndimage  # noqa: F401,E401
            splash.step('Loading the analysis engine…', 50)
            import sg_v4  # noqa: F401
            splash.step('Loading statistics and exports…', 70)
        except Exception:
            if splash is not None:
                splash.close()
            splash = None
        import sg_qt
        sys.exit(sg_qt.main(splash))
    import sg_v4
    sg_v4.gui()
except Exception:
    text = traceback.format_exc()
    try:
        (HERE / 'Tomadi_launch_error.txt').write_text(text, encoding='utf-8')
    except OSError:
        pass
    import tkinter as tk
    from tkinter import messagebox
    root = tk.Tk()
    root.withdraw()
    messagebox.showerror('SG Analyser Tomadi', 'The application could not start.\n\n' + text[-1500:] +
                         '\nDetails saved in Tomadi_launch_error.txt. If modules are missing, run INSTALL.bat.')
