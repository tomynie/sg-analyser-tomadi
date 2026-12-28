"""Loading screen of SG Analyser Tomadi (V10): logo, name and a progress bar while the program starts.

Uses PySide6 only, so it appears before the heavy scientific libraries are loaded. Nothing here touches the
analysis. Usage (Tomadi.pyw):

    splash = Splash(app); splash.step('Loading the analysis engine…', 40); ...; splash.finish(window)
"""
import time
from pathlib import Path

from PySide6 import QtCore, QtGui, QtWidgets
from PySide6.QtCore import Qt

ASSETS = Path(__file__).resolve().parent
BG_TOP, BG_BOTTOM, EDGE, ACCENT, FG, MUTED = '#132238', '#0a1220', '#24405a', '#60e2ef', '#e9f2ff', '#9aafc7'
W, H = 520, 330


class Splash(QtWidgets.QWidget):
    def __init__(self, app=None):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.SplashScreen |
                         Qt.WindowType.WindowStaysOnTopHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedSize(W, H)
        self.app = app or QtWidgets.QApplication.instance()
        self.value, self.shown_value, self.text = 0.0, 0.0, 'Starting…'
        self.phase = 0.0
        icon = ASSETS / 'app_icon.png'
        self.logo = QtGui.QPixmap(str(icon)) if icon.is_file() else QtGui.QPixmap()
        if not self.logo.isNull():
            self.logo = self.logo.scaled(104, 104, Qt.AspectRatioMode.KeepAspectRatio,
                                         Qt.TransformationMode.SmoothTransformation)
        self.timer = QtCore.QTimer(self, interval=16, timeout=self.tick)
        geo = QtGui.QGuiApplication.primaryScreen().availableGeometry()
        self.move(geo.center() - QtCore.QPoint(W // 2, H // 2))

    def start(self):
        self.show()
        self.timer.start()
        self.pump(.05)
        return self

    def pump(self, seconds=0.0):
        end = time.time() + seconds
        while True:
            self.app.processEvents()
            if time.time() >= end:
                break
            time.sleep(.01)

    def step(self, text, value):
        """Shows what is loading and moves the bar to value (0-100). Called between the slow imports."""
        self.text, self.value = text, float(value)
        self.pump(.12)

    def tick(self):
        self.shown_value += (self.value - self.shown_value) * .18
        self.phase = (self.phase + .012) % 1.0
        self.update()

    def finish(self, window=None):
        self.value = 100
        self.text = 'Ready'
        self.pump(.25)
        self.timer.stop()
        self.close()
        if window is not None:
            window.raise_()
            window.activateWindow()

    def paintEvent(self, e):
        p = QtGui.QPainter(self)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        r = QtCore.QRectF(self.rect()).adjusted(6, 6, -6, -6)
        for i in range(6, 0, -1):                     # soft shadow
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QtGui.QColor(0, 0, 0, 6 * i))
            p.drawRoundedRect(r.adjusted(-i + 2, -i + 4, i - 2, i), 20 + i, 20 + i)
        g = QtGui.QLinearGradient(r.topLeft(), r.bottomLeft())
        g.setColorAt(0, QtGui.QColor(BG_TOP))
        g.setColorAt(1, QtGui.QColor(BG_BOTTOM))
        p.setBrush(g)
        p.setPen(QtGui.QPen(QtGui.QColor(EDGE), 1))
        p.drawRoundedRect(r, 20, 20)
        glow = QtGui.QRadialGradient(QtCore.QPointF(r.center().x(), 108), 120)   # halo behind the logo
        glow.setColorAt(0, QtGui.QColor(96, 226, 239, 70))
        glow.setColorAt(1, QtGui.QColor(96, 226, 239, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(glow)
        p.drawEllipse(QtCore.QPointF(r.center().x(), 108), 120, 120)
        if not self.logo.isNull():                    # logo with rounded corners (the PNG has a white square)
            box = QtCore.QRectF(r.center().x() - self.logo.width() / 2, 52, self.logo.width(), self.logo.height())
            clip = QtGui.QPainterPath()
            clip.addRoundedRect(box.adjusted(6, 6, -6, -6), 20, 20)
            p.save()
            p.setClipPath(clip)
            p.drawPixmap(box.topLeft(), self.logo)
            p.restore()
        p.setPen(QtGui.QColor(FG))
        f = QtGui.QFont('Segoe UI', 19, QtGui.QFont.Weight.DemiBold)
        p.setFont(f)
        p.drawText(QtCore.QRectF(r.left(), 168, r.width(), 36), Qt.AlignmentFlag.AlignCenter, 'SG Analyser Tomadi')
        f = QtGui.QFont('Segoe UI', 8, QtGui.QFont.Weight.Bold)
        f.setLetterSpacing(QtGui.QFont.SpacingType.AbsoluteSpacing, 3)
        p.setFont(f)
        p.setPen(QtGui.QColor(ACCENT))
        p.drawText(QtCore.QRectF(r.left(), 204, r.width(), 20), Qt.AlignmentFlag.AlignCenter,
                   'V10  ·  STRESS GRANULE IMAGING  ·  XULAB')
        bar = QtCore.QRectF(r.left() + 70, 252, r.width() - 140, 6)          # progress bar
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QtGui.QColor('#1a2c3e'))
        p.drawRoundedRect(bar, 3, 3)
        done = QtCore.QRectF(bar.left(), bar.top(), bar.width() * max(.03, self.shown_value / 100), bar.height())
        g = QtGui.QLinearGradient(bar.topLeft(), bar.topRight())
        g.setColorAt(0, QtGui.QColor('#1b6fa8'))
        g.setColorAt(1, QtGui.QColor(ACCENT))
        p.setBrush(g)
        p.drawRoundedRect(done, 3, 3)
        x = done.left() + done.width() * self.phase                         # moving shine: the program is alive
        shine = QtGui.QLinearGradient(x - 30, 0, x + 30, 0)
        shine.setColorAt(0, QtGui.QColor(255, 255, 255, 0))
        shine.setColorAt(.5, QtGui.QColor(255, 255, 255, 110))
        shine.setColorAt(1, QtGui.QColor(255, 255, 255, 0))
        p.setBrush(shine)
        p.drawRoundedRect(done, 3, 3)
        p.setPen(QtGui.QColor(MUTED))
        p.setFont(QtGui.QFont('Segoe UI', 9))
        p.drawText(QtCore.QRectF(r.left(), 266, r.width(), 24), Qt.AlignmentFlag.AlignCenter, self.text)
        p.end()
