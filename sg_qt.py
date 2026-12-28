"""SG Analyser Tomadi V10, PySide6 interface (docs/QT_MIGRATION.md).

Same calculations as the classic Tk interface: every number comes from sg_v4 (compute, render, batch, scan,
conditions, corrections). This file only draws windows and collects choices; the checks before a batch are the
same, in the same order. Start: `python sg_qt.py` or START_QT.bat. The classic interface stays the default until
this one does everything it does.
"""
import copy
import json
import os
import queue
import threading
import traceback
from pathlib import Path

import numpy as np
from PIL import Image
from PySide6 import QtCore, QtGui, QtWidgets
from PySide6.QtCore import Qt

import sg_conditions
import sg_corrections
import sg_display
import sg_experiments as exp
import sg_manifest
import sg_outputs
import sg_tooltips
import sg_v4
from sg_theme import ACCENT, BG, BORDER, FG, MUTED, PANEL, VIEW

ASSETS = Path(__file__).resolve().parent
TITLE = 'SG Analyser Tomadi V10 | XULAB'
ORANGE, ORANGE_DIM, YELLOW, GREEN = '#ff9d3c', '#7a4a1c', '#ffd75e', '#4fd69c'
DEFAULTS = {'prominence': 30, 'threshold': 45, 'min_pixels': 1, 'count_min': 0, 'channel': 2, 'zoom': 1, 'bright': 100,
            'bg_radius': 8, 'local_min': 0, 'max_pixels': 0}
ENGINES = ('Fiji native', 'Local multiscale', 'Legacy Python')
SPLITS = ('Watershed', 'Progressive split', sg_v4.PROG2, sg_v4.HALF_MAX)
NO_SPLIT = 'Conservative (no split)'   # V10.3: the menu alone chooses the size method (no extra box to tick)
LEGEND = [('#1EA5FF', 'Cell contour', 'line'), ('#F5414B', 'Above threshold', 'box'), ('#23C869', 'Isolated area', 'box'),
          ('#EB5FDC', 'Estimated split', 'box'), ('#aaffaa', 'Counted (area measured)', 'ring'),
          ('#ffb347', 'Counted, no area', 'ring'), ('#f7a2ef', 'Counted, split area', 'ring'),
          ('#66eaff', 'Manual addition', 'ring')]

UI_DIR = Path(os.environ.get('LOCALAPPDATA') or Path.home()) / 'SG_Tomadi' / 'ui'
ARROWS = {'up': ((3, 9.5), (8, 4.5), (13, 9.5)), 'down': ((3, 6.5), (8, 11.5), (13, 6.5)),
          'tick': ((3.5, 8.5), (6.8, 11.5), (12.5, 4.8))}


def ui_asset(name, colour=ACCENT):
    """Small chevrons and tick for the stylesheet, drawn once as PNG (Qt needs a file path; written per user,
    outside OneDrive). Needs the QApplication to exist."""
    path = UI_DIR / f'{name}_{colour.lstrip("#")}_v2.png'
    if not path.is_file():
        try:
            UI_DIR.mkdir(parents=True, exist_ok=True)
            img = QtGui.QImage(64, 64, QtGui.QImage.Format.Format_ARGB32)
            img.fill(Qt.GlobalColor.transparent)
            p = QtGui.QPainter(img)
            p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
            p.scale(4, 4)
            pen = QtGui.QPen(QtGui.QColor(colour), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                             Qt.PenJoinStyle.RoundJoin)
            p.setPen(pen)
            p.drawPolyline(QtGui.QPolygonF([QtCore.QPointF(x, y) for x, y in ARROWS[name]]))
            p.end()
            if not img.save(str(path)):
                return ''
        except OSError:
            return ''
    return path.as_posix()


CARD, CARD_EDGE, HOVER, SELECT = '#0f1b2b', '#1d3246', '#1a2d42', '#1f4a63'


def style():
    up, down = ui_asset('up'), ui_asset('down')
    return f"""
QWidget {{ background: {BG}; color: {FG}; font-family: 'Segoe UI Variable Text', 'Segoe UI'; font-size: 10pt; }}
QMainWindow::separator {{ background: {BORDER}; }}
QFrame#Card {{ background: {CARD}; border: 1px solid {CARD_EDGE}; border-radius: 12px; }}
QFrame#Card QLabel, QFrame#Card QCheckBox {{ background: transparent; }}
QFrame#Card QWidget#Transparent {{ background: transparent; }}
QLabel#Header {{ font-size: 18pt; font-weight: 600; background: transparent; }}
QLabel#Subtle {{ color: {MUTED}; background: transparent; }}
QLabel#Tagline {{ color: {MUTED}; font-size: 8.5pt; letter-spacing: 3px; background: transparent; }}
QLabel#Metric {{ color: {ACCENT}; font-weight: 600; background: transparent; }}
QLabel#Section {{ color: {ACCENT}; font-size: 8.5pt; font-weight: 700; letter-spacing: 2px; background: transparent; }}
QLabel#Brand {{ color: {ACCENT}; font-weight: 800; letter-spacing: 4px; background: transparent; padding-left: 10px; }}
QPushButton {{ background: {HOVER}; border: 1px solid #2b4760; border-radius: 8px; padding: 6px 14px; }}
QPushButton:hover {{ border-color: {ACCENT}; background: #22405a; }}
QPushButton:pressed {{ background: #11202f; }}
QPushButton:disabled {{ color: #5d7085; border-color: #22364a; background: #142233; }}
QPushButton#Accent {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #1aa6b8, stop:1 #1b6fa8); border: none;
                     color: #ffffff; font-weight: 600; padding: 7px 18px; }}
QPushButton#Accent:hover {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #29c3d4, stop:1 #2585c4); }}
QPushButton#Mode {{ background: transparent; border: 1px solid #2b4760; border-radius: 15px; padding: 6px 16px;
                   color: {MUTED}; font-weight: 600; }}
QPushButton#Mode:hover {{ color: {FG}; border-color: {ACCENT}; }}
QPushButton#Mode:checked {{ background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #1aa6b8, stop:1 #1b6fa8);
                           color: #ffffff; border: none; }}
QPushButton#Step {{ padding: 0; min-width: 24px; max-width: 24px; min-height: 24px; max-height: 24px; border-radius: 12px;
                   font-size: 13pt; font-weight: 700; color: {ACCENT}; background: #15283b; border: 1px solid #2f5a74; }}
QPushButton#Step:hover {{ background: {ACCENT}; color: {BG}; border-color: {ACCENT}; }}
QPushButton#Tool {{ background: #0c1624; border: 1px solid #263f57; border-radius: 9px; padding: 5px 12px; color: {MUTED};
                   font-weight: 600; }}
QPushButton#Tool:hover {{ color: {FG}; border-color: #00e5ff; }}
QPushButton#Tool:checked {{ color: #00e5ff; border: 1px solid #00e5ff;
                           background: qlineargradient(x1:0, y1:0, x2:0, y2:1, stop:0 #0f3346, stop:1 #0a1c2b); }}
QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox {{ background: #0c1624; border: 1px solid #263f57; border-radius: 7px;
    padding: 4px 8px; selection-background-color: {SELECT}; }}
QComboBox:hover, QLineEdit:hover, QSpinBox:hover, QDoubleSpinBox:hover {{ border-color: #3b6b88; }}
QComboBox:focus, QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus {{ border-color: {ACCENT}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox::down-arrow {{ image: url("{down}"); width: 12px; height: 12px; }}
QComboBox QAbstractItemView {{ background: {CARD}; border: 1px solid {CARD_EDGE}; selection-background-color: {SELECT};
    outline: none; padding: 4px; }}
QSpinBox::up-button, QDoubleSpinBox::up-button {{ subcontrol-origin: border; subcontrol-position: top right; width: 18px;
    border-left: 1px solid #263f57; border-top-right-radius: 7px; background: #15283b; }}
QSpinBox::down-button, QDoubleSpinBox::down-button {{ subcontrol-origin: border; subcontrol-position: bottom right; width: 18px;
    border-left: 1px solid #263f57; border-bottom-right-radius: 7px; background: #15283b; }}
QSpinBox::up-button:hover, QDoubleSpinBox::up-button:hover, QSpinBox::down-button:hover, QDoubleSpinBox::down-button:hover
    {{ background: #24506b; }}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ image: url("{up}"); width: 10px; height: 10px; }}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ image: url("{down}"); width: 10px; height: 10px; }}
QSpinBox#Plain, QDoubleSpinBox#Plain {{ padding: 4px 6px; qproperty-alignment: AlignCenter; min-width: 52px; }}
QTabWidget::pane {{ border: none; background: transparent; top: 6px; }}
QTabWidget > QWidget {{ background: transparent; }}
QTabBar {{ background: transparent; }}
QTabBar::tab {{ background: transparent; color: {MUTED}; padding: 6px 11px; border: none; border-radius: 13px; margin-right: 3px; }}
QTabBar::tab:hover {{ color: {FG}; background: {HOVER}; }}
QTabBar::tab:selected {{ background: {SELECT}; color: #ffffff; font-weight: 600; }}
QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
QSlider {{ background: transparent; }}
QSlider:horizontal {{ min-height: 26px; }}
QSlider::groove:horizontal {{ height: 4px; background: #1d3447; border-radius: 2px; margin: 0 9px; }}
QSlider::sub-page:horizontal {{ background: qlineargradient(x1:0, x2:1, stop:0 #1b6fa8, stop:1 {ACCENT}); border-radius: 2px; }}
QSlider::handle:horizontal {{ background: #ffffff; border: 3px solid {ACCENT}; width: 12px; height: 12px; margin: -7px -9px;
    border-radius: 9px; }}
QCheckBox {{ spacing: 8px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid #3b6b88; border-radius: 5px; background: #0c1624; }}
QCheckBox::indicator:hover {{ border-color: {ACCENT}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; image: url("{ui_asset('tick', BG)}"); }}
QCheckBox::indicator:disabled {{ border-color: #22364a; background: #142233; }}
QCheckBox::indicator:checked:disabled {{ border-color: #3d7f8f; background: #2f6878; image: url("{ui_asset('tick', BG)}"); }}
QMenuBar {{ background: {BG}; padding: 2px 6px; }}
QMenuBar::item {{ padding: 4px 10px; border-radius: 6px; background: transparent; }}
QMenu {{ background: {CARD}; border: 1px solid {CARD_EDGE}; border-radius: 8px; padding: 6px; }}
QMenu::item {{ padding: 6px 22px 6px 14px; border-radius: 6px; }}
QMenu::separator {{ height: 1px; background: {CARD_EDGE}; margin: 5px 8px; }}
QMenu::item:selected, QMenuBar::item:selected {{ background: {SELECT}; }}
QScrollBar:vertical {{ background: transparent; width: 8px; margin: 2px; border: none; }}
QScrollBar::handle:vertical {{ background: #2a4a62; min-height: 28px; border-radius: 3px; }}
QScrollBar::handle:vertical:hover {{ background: #3f7896; }}
QScrollBar:horizontal {{ background: transparent; height: 8px; margin: 2px; border: none; }}
QScrollBar::handle:horizontal {{ background: #2a4a62; min-width: 28px; border-radius: 3px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
QToolTip {{ background: {CARD}; color: {FG}; border: 1px solid {ACCENT}; border-radius: 6px; padding: 7px; }}
QFrame#Viewport {{ background: {VIEW}; border: 1px solid {CARD_EDGE}; border-radius: 12px; }}
QProgressBar {{ border: none; border-radius: 4px; background: #1a2c3e; text-align: center; color: #ffffff; max-height: 8px; }}
QProgressBar::chunk {{ background: qlineargradient(x1:0, x2:1, stop:0 #1b6fa8, stop:1 {ACCENT}); border-radius: 4px; }}
QDialog {{ background: {BG}; }}
"""


def to_qimage(img):
    img = img.convert('RGB')
    w, h = img.size
    return QtGui.QImage(img.tobytes(), w, h, 3 * w, QtGui.QImage.Format.Format_RGB888).copy()


def config_path():
    return Path.home() / '.sg_tomhadi_v4.json'


def load_cfg():
    try:
        d = json.loads(config_path().read_text())
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def save_cfg(**kv):
    try:
        config_path().write_text(json.dumps({**load_cfg(), **kv}))
    except OSError:
        pass


def card():
    """Rounded panel of the main window (style 'Card')."""
    c = QtWidgets.QFrame()
    c.setObjectName('Card')
    return c


# ---------------------------------------------------------------- image panel
class DropArea(QtWidgets.QWidget):
    """A page that accepts folders or image files dropped from the Explorer (V10.3)."""

    def __init__(self, on_drop):
        super().__init__()
        self.on_drop = on_drop
        self.setAcceptDrops(True)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() and any(u.isLocalFile() for u in e.mimeData().urls()):
            e.acceptProposedAction()

    def dragMoveEvent(self, e):
        self.dragEnterEvent(e)

    def dropEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()]
        if paths:
            e.acceptProposedAction()
            self.on_drop(paths)


def dropped_folders(paths):
    """Folders to open for dropped paths: a folder as it is, a file -> its folder; order kept, no duplicates."""
    out = []
    for p in paths:
        p = Path(p)
        f = p if p.is_dir() else p.parent if p.is_file() else None
        if f is not None and f.resolve() not in out:
            out.append(f.resolve())
    return out


class ImageView(QtWidgets.QWidget):
    """One of the two linked panels: shows a crop of the rendered image (zoom and centre shared with the other)."""
    clicked = QtCore.Signal(float, float)       # relative image position of a click (no drag)
    panned = QtCore.Signal()

    def __init__(self, win):
        super().__init__()
        self.win, self.image, self.box, self.drag = win, None, None, None
        self.setMinimumSize(200, 200)
        self.setMouseTracking(True)

    def set_image(self, img):
        self.image = to_qimage(img) if img is not None else None
        self.update()

    def paintEvent(self, e):
        p = QtGui.QPainter(self)
        p.fillRect(self.rect(), QtGui.QColor(VIEW))
        if self.image is None:
            p.setPen(QtGui.QColor('white'))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, 'No image available')
            self.box = None
            return
        z = max(1, self.win.zoom())
        W, H = self.image.width(), self.image.height()
        ww, hh = W / z, H / z
        cx, cy = self.win.center
        x = max(0, min(W - ww, cx * W - ww / 2))
        y = max(0, min(H - hh, cy * H - hh / 2))
        src = QtCore.QRectF(round(x), round(y), round(ww), round(hh))
        k = min(self.width() / src.width(), self.height() / src.height())
        dw, dh = int(src.width() * k), int(src.height() * k)
        dst = QtCore.QRectF((self.width() - dw) / 2, (self.height() - dh) / 2, dw, dh)
        p.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform, False)
        p.drawImage(dst, self.image, src)
        self.box = (dst, x / W, y / H, ww / W, hh / H)

    def rel(self, pos):
        if not self.box:
            return None
        dst, x, y, ww, hh = self.box
        if not dst.contains(pos):
            return None
        return x + (pos.x() - dst.x()) / dst.width() * ww, y + (pos.y() - dst.y()) / dst.height() * hh

    def mousePressEvent(self, e):
        if self.box is None:
            return
        pan = e.button() == Qt.MouseButton.RightButton or self.win.edit_mode() == 'Navigate'
        if e.button() == Qt.MouseButton.LeftButton and not pan:
            r = self.rel(e.position())
            if r:
                self.clicked.emit(*r)
            return
        dst, x, y, ww, hh = self.box
        self.drag = dict(x=e.position().x(), y=e.position().y(), cx=x + ww / 2, cy=y + hh / 2, sx=ww / dst.width(),
                         sy=hh / dst.height(), ww=ww, hh=hh, moved=False, left=e.button() == Qt.MouseButton.LeftButton)
        self.setCursor(Qt.CursorShape.ClosedHandCursor)

    def mouseMoveEvent(self, e):
        d = self.drag
        if not d:
            return
        dx, dy = e.position().x() - d['x'], e.position().y() - d['y']
        if abs(dx) + abs(dy) > 3:
            d['moved'] = True
        if d['moved']:
            self.win.center[:] = [max(d['ww'] / 2, min(1 - d['ww'] / 2, d['cx'] - dx * d['sx'])),
                                  max(d['hh'] / 2, min(1 - d['hh'] / 2, d['cy'] - dy * d['sy']))]
            self.panned.emit()

    def mouseReleaseEvent(self, e):
        d, self.drag = self.drag, None
        self.win.update_cursor()
        if d and not d['moved'] and d['left']:
            r = self.rel(e.position())
            if r:
                self.clicked.emit(*r)

    def wheelEvent(self, e):
        self.win.zoom_by(1 if e.angleDelta().y() > 0 else -1)


# ---------------------------------------------------------------- small dialogs
def ask(parent, title, text):
    return QtWidgets.QMessageBox.question(parent, title, text) == QtWidgets.QMessageBox.StandardButton.Yes


class ConditionsDialog(QtWidgets.QDialog):
    """Same table as sg_conditions_ui (Tk): orange rows must be chosen before a batch."""
    LABELS = {'exact': ('Recognised', GREEN), 'csv': ('conditions.csv', GREEN), 'manual': ('Chosen', GREEN),
              'typo': ('Typo corrected: check', YELLOW), 'conflict': ('Conflict: choose', ORANGE),
              'ambiguous': ('Ambiguous: choose', ORANGE), 'unknown': ('Unknown: choose', ORANGE)}

    def __init__(self, parent, detections, meta, custom):
        super().__init__(parent)
        self.setWindowTitle('Conditions | XULAB')
        self.changes, self.remember = {}, []
        lay = QtWidgets.QVBoxLayout(self)
        h = QtWidgets.QLabel('Conditions')
        h.setObjectName('Header')
        lay.addWidget(h)
        t = QtWidgets.QLabel('Read from the folder name, else from the first word of the file name. Orange rows block the '
                             'batch until you choose their condition. Typos are corrected automatically: check the yellow '
                             'rows. "Remember" keeps the spelling for the next datasets (e.g. Glu = Glutamine in this lab).')
        t.setWordWrap(True)
        lay.addWidget(t)
        grid = QtWidgets.QGridLayout()
        lay.addLayout(grid)
        for j, head in enumerate(('Read from', 'Images', 'Status', 'Condition', 'Remember', '')):
            lab = QtWidgets.QLabel(head)
            lab.setObjectName('Subtle')
            grid.addWidget(lab, 0, j)
        names = sorted(set(sg_conditions.vocabulary(custom).values()), key=lambda n: (n != 'Control', n))
        self.rows, self.glowing = [], []
        for i, ((source, cond, status, note), keys) in enumerate(sg_conditions.groups(detections), 1):
            cur = {meta.get(k, (cond,))[0] for k in keys}
            value = cur.pop() if len(cur) == 1 else cond
            label, color = self.LABELS[status]
            grid.addWidget(QtWidgets.QLabel(source), i, 0)
            grid.addWidget(QtWidgets.QLabel(str(len(keys))), i, 1)
            st = QtWidgets.QLabel(label)
            st.setStyleSheet(f'color: {color}; font-weight: 700;')
            grid.addWidget(st, i, 2)
            box = QtWidgets.QComboBox()
            box.setEditable(True)
            box.addItems(names)
            box.setCurrentText('' if status in ('ambiguous', 'unknown') else value)
            box.setMinimumWidth(180)
            grid.addWidget(box, i, 3)
            keep = QtWidgets.QCheckBox()
            keep.setChecked(status in ('ambiguous', 'typo'))
            if status in ('ambiguous', 'typo', 'unknown') and sg_conditions.rememberable(source):
                grid.addWidget(keep, i, 4)
            if note:
                n = QtWidgets.QLabel(note)
                n.setObjectName('Subtle')
                grid.addWidget(n, i, 5)
            if status in sg_conditions.BLOCKING:
                self.glowing.append(box)
            self.rows.append((keys, status, source, box, keep, value))
        self.msg = QtWidgets.QLabel('')
        self.msg.setStyleSheet(f'color: {ORANGE};')
        lay.addWidget(self.msg)
        bar = QtWidgets.QDialogButtonBox(QtWidgets.QDialogButtonBox.StandardButton.Apply |
                                         QtWidgets.QDialogButtonBox.StandardButton.Cancel)
        bar.button(QtWidgets.QDialogButtonBox.StandardButton.Apply).clicked.connect(self.apply)
        bar.rejected.connect(self.reject)
        lay.addWidget(bar)
        self.k = 0
        self.timer = QtCore.QTimer(self, interval=550, timeout=self.glow)
        self.timer.start()
        self.glow()

    def glow(self):
        self.k ^= 1
        for b in self.glowing:
            b.setStyleSheet(f'border: 2px solid {ORANGE if self.k else ORANGE_DIM};')

    def apply(self):
        changes, missing, remember = {}, [], []
        for keys, status, source, box, keep, value in self.rows:
            v = ' '.join(box.currentText().split())
            if not v:
                missing.append(source)
                continue
            if v != value or status in sg_conditions.BLOCKING:
                changes.update({k: v for k in keys})
            if keep.isChecked() and status in ('ambiguous', 'typo', 'unknown') and sg_conditions.rememberable(source):
                remember.append((source, v))
        if missing:
            self.msg.setText('Choose a condition for: ' + ', '.join(missing))
            return
        self.changes, self.remember = changes, remember
        self.accept()


class OutputsDialog(QtWidgets.QDialog):
    """Same choices as sg_outputs_ui (Tk)."""
    def __init__(self, parent, selected, profiles):
        super().__init__(parent)
        import sg_outputs_ui
        self.presets = sg_outputs_ui.PRESETS
        self.setWindowTitle('Outputs | XULAB')
        self.profiles = dict(profiles)
        lay = QtWidgets.QVBoxLayout(self)
        h = QtWidgets.QLabel('Files written by the batch')
        h.setObjectName('Header')
        lay.addWidget(h)
        t = QtWidgets.QLabel('Results are identical whatever you tick: only the files written change. '
                             'Control images unticked = faster run.')
        t.setWordWrap(True)
        lay.addWidget(t)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel('Configuration'))
        self.box = QtWidgets.QComboBox()
        self.box.setMinimumWidth(240)
        row.addWidget(self.box)
        row.addStretch()
        lay.addLayout(row)
        self.checks = {}
        for k in sg_outputs.ALL:
            c = QtWidgets.QCheckBox(sg_outputs.OUTPUTS[k][0])
            c.setChecked(k in selected)
            c.toggled.connect(self.refresh)
            self.checks[k] = c
            lay.addWidget(c)
        always = QtWidgets.QCheckBox('Always: ' + sg_outputs.ALWAYS)
        always.setChecked(True)
        always.setEnabled(False)
        lay.addWidget(always)
        self.box.activated.connect(self.pick)
        bar = QtWidgets.QHBoxLayout()
        for text, f in (('Save as…', self.save_as), ('Delete', self.delete)):
            b = QtWidgets.QPushButton(text)
            b.clicked.connect(f)
            bar.addWidget(b)
        bar.addStretch()
        ok = QtWidgets.QPushButton('Apply')
        ok.setObjectName('Accent')
        ok.clicked.connect(self.accept)
        bar.addWidget(ok)
        lay.addLayout(bar)
        self.refresh()

    def all(self):
        return {**self.presets, **self.profiles}

    def keys(self):
        return tuple(k for k in sg_outputs.ALL if self.checks[k].isChecked())

    def refresh(self):
        now = self.keys()
        self.box.blockSignals(True)
        self.box.clear()
        self.box.addItems(list(self.all()))
        name = next((n for n, v in self.all().items() if tuple(v) == now), '')
        self.box.setCurrentIndex(self.box.findText(name) if name else -1)
        self.box.blockSignals(False)

    def pick(self):
        keys = self.all().get(self.box.currentText())
        if keys is not None:
            for k, c in self.checks.items():
                c.blockSignals(True)
                c.setChecked(k in keys)
                c.blockSignals(False)
            self.refresh()

    def save_as(self):
        name, ok = QtWidgets.QInputDialog.getText(self, 'Save configuration', 'Name of this configuration:')
        name = ' '.join(name.split())
        if not ok or not name:
            return
        if name in self.presets:
            QtWidgets.QMessageBox.critical(self, 'Save configuration', 'This name is a built-in configuration.')
            return
        self.profiles[name] = list(self.keys())
        self.refresh()

    def delete(self):
        if self.box.currentText() in self.profiles:
            del self.profiles[self.box.currentText()]
            self.refresh()


class ExperimentDialog(QtWidgets.QDialog):
    """Same fields and checks as the Tk Experiment Manager."""
    def __init__(self, parent, experiment, conditions):
        super().__init__(parent)
        self.setWindowTitle('Experiment Manager | XULAB')
        self.conditions = conditions
        lay = QtWidgets.QVBoxLayout(self)
        h = QtWidgets.QLabel('Experiment Manager')
        h.setObjectName('Header')
        lay.addWidget(h)
        t = QtWidgets.QLabel('One ID per biological experiment. Reuse it for all conditions from the same experiment. '
                             'Wells and photos are read from filenames.')
        t.setWordWrap(True)
        lay.addWidget(t)
        form = QtWidgets.QFormLayout()
        lay.addLayout(form)
        self.vals = {}
        for k, title in [('id', 'Experiment ID'), ('name', 'Experiment name (optional)'), ('passage', 'Cell passage (optional)'),
                         ('date', 'Acquisition date (YYYY-MM-DD, optional)')]:
            e = QtWidgets.QLineEdit(experiment.get(k, exp.DEFAULT[k]))
            form.addRow(title, e)
            self.vals[k] = e
        box = QtWidgets.QGroupBox('Statistics')
        f2 = QtWidgets.QFormLayout(box)
        for k, title, options in [('design', 'Design', ['Matched', 'Independent']), ('test', 'Method', ['Nonparametric', 'Parametric']),
                                  ('comparisons', 'Compare', ['Control only', 'All pairs']),
                                  ('plot_level', 'Plot dots', ['Cells / images', 'Wells', 'Experiments']),
                                  ('stars', 'Graph stars', ['Lab Prism file (cells: mixed-effects + Dunnett)', 'Biological experiments (Tomadi tests)'])]:
            c = QtWidgets.QComboBox()
            c.addItems(options)
            c.setCurrentText(experiment.get(k, exp.DEFAULT[k]))
            c.currentTextChanged.connect(self.reach)
            f2.addRow(title, c)
            self.vals[k] = c
        lay.addWidget(box)
        self.warn = QtWidgets.QLabel()
        self.warn.setWordWrap(True)
        self.warn.setStyleSheet('color: #C0762B;')
        lay.addWidget(self.warn)
        n = QtWidgets.QLabel('No p-values unless independent experiments are confirmed and at least three eligible experiments are '
                             'available. Blank ID = descriptive results only (unless image overrides are supplied).')
        n.setWordWrap(True)
        lay.addWidget(n)
        ok = QtWidgets.QPushButton('Save experiment')
        ok.setObjectName('Accent')
        ok.clicked.connect(self.save)
        lay.addWidget(ok, alignment=Qt.AlignmentFlag.AlignRight)
        self.result_ = None
        self.reach()
        self.setMinimumWidth(560)

    def values(self):
        return {k: (v.text() if isinstance(v, QtWidgets.QLineEdit) else v.currentText()).strip() for k, v in self.vals.items()}

    def reach(self, *_):
        self.warn.setText(exp.design_warning(self.conditions, self.values()))

    def save(self):
        import datetime
        new = self.values()
        try:
            if new['date']:
                datetime.date.fromisoformat(new['date'])
        except Exception as e:
            QtWidgets.QMessageBox.critical(self, 'Experiment', str(e))
            return
        self.result_ = new
        self.accept()


class DisplayDialog(QtWidgets.QDialog):
    """Same choices as sg_display.dialog (Tk): display only, never a measurement."""
    def __init__(self, parent, prefs):
        super().__init__(parent)
        self.setWindowTitle('Display | XULAB')
        self.result_ = None
        lay = QtWidgets.QVBoxLayout(self)
        h = QtWidgets.QLabel('Display')
        h.setObjectName('Header')
        lay.addWidget(h)
        lay.addWidget(QtWidgets.QLabel('What the window shows. Measurements and exported files never change.'))
        cols = QtWidgets.QHBoxLayout()
        lay.addLayout(cols)
        left, right = QtWidgets.QVBoxLayout(), QtWidgets.QVBoxLayout()
        cols.addLayout(left)
        cols.addSpacing(30)
        cols.addLayout(right)
        for l in (left, right):
            l.setAlignment(Qt.AlignmentFlag.AlignTop)

        def head(l, text):
            lab = QtWidgets.QLabel(text)
            lab.setObjectName('Subtle')
            l.addWidget(lab)

        head(left, 'Line under the images')
        self.iv = {}
        for k, label in sg_display.INFO.items():
            self.iv[k] = QtWidgets.QCheckBox(label)
            self.iv[k].setChecked(k in prefs['info'])
            left.addWidget(self.iv[k])
        head(left, 'Bottom bar')
        self.lv, self.hv = QtWidgets.QCheckBox('Colour legend'), QtWidgets.QCheckBox('Mouse hints')
        self.lv.setChecked(prefs['legend'])
        self.hv.setChecked(prefs['hints'])
        left.addWidget(self.lv)
        left.addWidget(self.hv)
        head(right, 'Views offered in the image panels')
        self.vv = {}
        for k in sg_display.VIEWS:
            self.vv[k] = QtWidgets.QCheckBox(k)
            self.vv[k].setChecked(k in prefs['views'])
            right.addWidget(self.vv[k])
        bar = QtWidgets.QHBoxLayout()
        every = QtWidgets.QPushButton('Show everything')
        every.clicked.connect(lambda: self.done_with(dict(sg_display.DEFAULT)))
        bar.addWidget(every)
        bar.addStretch()
        cancel = QtWidgets.QPushButton('Cancel')
        cancel.clicked.connect(self.reject)
        bar.addWidget(cancel)
        ok = QtWidgets.QPushButton('Apply')
        ok.setObjectName('Accent')
        ok.clicked.connect(lambda: self.done_with(None))
        bar.addWidget(ok)
        lay.addLayout(bar)

    def done_with(self, new):
        self.result_ = sg_display.clean(new or {'info': [k for k in sg_display.INFO if self.iv[k].isChecked()],
                                               'legend': self.lv.isChecked(), 'hints': self.hv.isChecked(),
                                               'views': [k for k in sg_display.VIEWS if self.vv[k].isChecked()]})
        self.accept()


class AuditDialog(QtWidgets.QDialog):
    """Maxima audit of the current image (sg_audit, same as the classic interface)."""
    def __init__(self, parent, snapshot, settings):
        super().__init__(parent)
        import sg_audit
        self.audit, self.snapshot, self.s = sg_audit, snapshot, settings
        self.setWindowTitle('Maxima audit')
        self.resize(680, 480)
        lay = QtWidgets.QVBoxLayout(self)
        h = QtWidgets.QLabel(f"{settings.engine}: {len(snapshot['raw_peaks'])} raw → {snapshot['results'][0][-1]['count']} counted")
        h.setObjectName('Metric')
        lay.addWidget(h)
        self.text = QtWidgets.QPlainTextEdit(sg_audit.summary(snapshot))
        self.text.setReadOnly(True)
        lay.addWidget(self.text, 1)
        bar = QtWidgets.QHBoxLayout()
        for label, f in (('Export exact signal and coordinates', self.export), ('Compare Fiji List…', self.compare)):
            b = QtWidgets.QPushButton(label)
            b.clicked.connect(f)
            bar.addWidget(b)
        bar.addStretch()
        lay.addLayout(bar)

    def export(self):
        f = QtWidgets.QFileDialog.getExistingDirectory(self, 'Export current-image Fiji audit')
        if f:
            QtWidgets.QMessageBox.information(self, 'Audit saved', str(self.audit.export(f, self.snapshot, self.s, sg_v4.run_id())))

    def compare(self):
        if self.s.engine != 'Fiji native':
            QtWidgets.QMessageBox.warning(self, 'Comparison', 'Use Fiji native for a reference comparison.')
            return
        f, _ = QtWidgets.QFileDialog.getOpenFileName(self, 'Fiji Find Maxima List saved as CSV or TSV', '',
                                                     'Fiji table (*.csv *.tsv *.txt);;All files (*.*)')
        if not f:
            return
        try:
            text, only_fiji, only_app = self.audit.compare(f, self.snapshot)
            self.text.appendPlainText('\n' + text)
            if ask(self, 'Comparison', text + '\nSave coordinate differences?'):
                dest = QtWidgets.QFileDialog.getExistingDirectory(self, 'Save comparison folder')
                if dest:
                    path = self.audit.save_comparison(dest, sg_v4.run_id(), text, only_fiji, only_app, self.snapshot['m'])
                    QtWidgets.QMessageBox.information(self, 'Saved', str(path))
        except Exception as exc:
            QtWidgets.QMessageBox.critical(self, 'Comparison failed', str(exc))


class CellposeDialog(QtWidgets.QDialog):
    """Images without a cell mask and the Cellpose settings (defaults of Cellpose_Auto_V4), sg_cellpose."""
    def __init__(self, parent, todo, state):
        super().__init__(parent)
        import sg_cellpose
        self.cp = sg_cellpose
        self.setWindowTitle('Cell masks | Cellpose')
        self.cfg = None
        lay = QtWidgets.QVBoxLayout(self)
        h = QtWidgets.QLabel(f'{len(todo)} image(s) have no cell mask')
        h.setObjectName('Header')
        lay.addWidget(h)
        names = QtWidgets.QPlainTextEdit('\n'.join(str(p.name) for p in todo))
        names.setReadOnly(True)
        names.setMaximumHeight(110)
        lay.addWidget(names)
        t = QtWidgets.QLabel('Cellpose draws the cells; Tomadi then counts the granules inside them. A _cp_masks.tif is written next '
                             'to each image (16-bit labels, readable in Fiji and Cellpose); nothing is replaced. Versions, model and '
                             'settings are recorded in tomadi_cellpose.json. Check the outlines before the batch.')
        t.setWordWrap(True)
        lay.addWidget(t)
        ok, why = state
        st = QtWidgets.QLabel(why)
        st.setStyleSheet(f'color: {GREEN if ok else ORANGE};')
        st.setWordWrap(True)
        lay.addWidget(st)
        box = QtWidgets.QGroupBox('Settings (defaults of Cellpose_Auto_V4)')
        form = QtWidgets.QFormLayout(box)
        self.fields = {}
        for k, label in sg_cellpose.LABELS.items():
            v = sg_cellpose.DEFAULTS[k]
            e = QtWidgets.QLineEdit('' if v is None else str(v))
            form.addRow(label, e)
            self.fields[k] = e
        lay.addWidget(box)
        import sg_cells_qt
        self.choice = sg_cells_qt.ModelChoice(parent, advanced_button=False)          # V10.2: the 5 models (Cellpose 4 + Training HADI V1)
        lay.addWidget(self.choice)
        self.msg = QtWidgets.QLabel('')
        self.msg.setStyleSheet(f'color: {ORANGE};')
        lay.addWidget(self.msg)
        bar = QtWidgets.QHBoxLayout()
        bar.addStretch()
        cancel = QtWidgets.QPushButton('Not now')
        cancel.clicked.connect(self.reject)
        bar.addWidget(cancel)
        self.go = QtWidgets.QPushButton('Segment with Cellpose')
        self.go.setObjectName('Accent')
        self.go.setEnabled(ok)
        self.go.clicked.connect(self.start)
        bar.addWidget(self.go)
        lay.addLayout(bar)

    def start(self):
        try:
            self.choice.advanced = {k: e.text() for k, e in self.fields.items()}
            self.cfg = self.choice.settings()
            self.cfg.pop('model_choice', None)
        except (ValueError, TypeError, FileNotFoundError) as e:
            self.msg.setText(str(e) or 'Invalid settings.')
            return
        self.accept()


# ---------------------------------------------------------------- main window
class MainWindow(QtWidgets.QMainWindow):
    def __init__(self, ask_trusted=True):
        super().__init__()
        self.ask_trusted = ask_trusted
        self.setWindowTitle(TITLE)
        icon = ASSETS / 'app_icon.png'
        if icon.is_file():
            self.setWindowIcon(QtGui.QIcon(str(icon)))
        scr = QtGui.QGuiApplication.primaryScreen().availableGeometry()
        self.resize(min(1440, scr.width() - 40), min(880, scr.height() - 60))
        # state (same meaning as in the Tk interface)
        self.folder, self.pp, self.log, self.meta, self.detections = None, [], [], {}, {}
        self.cache, self.ids_cache, self.undo_stack = {}, {}, []
        self.d, self.current, self.preview_signature, self.busy, self.last_output = None, None, None, False, None
        self.edits = sg_corrections.Store()
        self.experiment = dict(exp.DEFAULT)
        self.center = [.5, .5]
        self.render_cache, self.render_source = {}, None
        self.q = queue.Queue()
        self.out_choice = self.saved_outputs()
        self.display_prefs = sg_display.clean(load_cfg().get('display'))
        self.info_parts = {}
        self.build()
        self.preview_timer = QtCore.QTimer(self, singleShot=True, interval=230, timeout=self.refresh)
        self.poll_timer = QtCore.QTimer(self, interval=120, timeout=self.poll)
        self.glow_timer = QtCore.QTimer(self, interval=550, timeout=self.glow)
        self.glow_on = 0
        fiji = load_cfg().get('fiji_dir', '')
        if fiji:
            self.fiji_dir = fiji
        self.update_cursor()

    # ----- building
    def build(self):
        self.fiji_dir = ''
        central = QtWidgets.QWidget()
        self.setCentralWidget(central)
        root = QtWidgets.QVBoxLayout(central)
        root.setContentsMargins(14, 10, 14, 8)
        root.setSpacing(8)
        head = card()
        top = QtWidgets.QHBoxLayout(head)
        top.setContentsMargins(14, 8, 14, 8)
        logo = QtWidgets.QLabel()
        if (ASSETS / 'app_icon.png').is_file():
            logo.setPixmap(QtGui.QPixmap(str(ASSETS / 'app_icon.png')).scaled(48, 48, Qt.AspectRatioMode.KeepAspectRatio,
                                                                            Qt.TransformationMode.SmoothTransformation))
        top.addWidget(logo)
        h = QtWidgets.QLabel('SG Analyser Tomadi V10')
        h.setObjectName('Header')
        top.addWidget(h)
        top.addSpacing(14)
        s = QtWidgets.QLabel('STRESS GRANULE IMAGING')
        s.setObjectName('Tagline')
        top.addWidget(s)
        top.addStretch()
        # V10.2: the ways of working, one page each, in the order of the work. Stack index of each page:
        # 0 Cells, 1 Granules, 2 Full automatic, 3 Microscope (.lif) (indices kept from the first V10.2 pages).
        self.mode_buttons = []
        modes = QtWidgets.QButtonGroup(self)
        for i, (text, tip) in ((3, ('①  Microscope (.lif)', 'The raw Leica file: one folder per condition, three TIFFs per '
                                                              'field of view (merged MAX, G3BP1 MAX, original Z-stack).')),
                               (0, ('②  Cells', 'Segment the cells with Cellpose, check and correct them (tools and shortcuts '
                                                'of the Cellpose GUI). Masks are saved next to their images.')),
                               (1, ('③  Granules', 'Count the granules in the cells (the usual analysis).')),
                               (2, ('④  Full automatic', 'Cells, then granules, then every file, in one go: choose once at '
                                                         'the start, nothing more to do.'))):
            b = QtWidgets.QPushButton(text)
            b.setObjectName('Mode')
            b.setCheckable(True)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setToolTip(tip)
            b.clicked.connect(lambda _=False, i=i: self.set_mode(i))
            b.page = i
            modes.addButton(b)
            top.addWidget(b)
            self.mode_buttons.append(b)
        top.addSpacing(18)
        self.btn_open = self.button('Open dataset…', lambda: self.open_folder(), accent=True)
        top.addWidget(self.btn_open)
        self.btn_several = self.button('Several folders…', self.open_folders)
        top.addWidget(self.btn_several)
        b = QtWidgets.QLabel('XULAB')
        b.setObjectName('Brand')
        top.addWidget(b)
        root.addWidget(head)
        import sg_cells_qt
        self.stack = QtWidgets.QStackedWidget()
        root.addWidget(self.stack, 1)
        self.cells_page = sg_cells_qt.CellsPage(self)
        self.stack.addWidget(self.cells_page)
        granules = DropArea(self.drop_dataset)          # V10.3: drop folders or images on the page
        granules.setToolTip('Drop a folder (or several, or images) here to open them.')
        self.stack.addWidget(granules)
        self.auto_page = sg_cells_qt.AutoPage(self)
        self.stack.addWidget(self.auto_page)
        import sg_lif_qt
        self.lif_page = sg_lif_qt.LifPage(self)
        self.stack.addWidget(self.lif_page)
        root = QtWidgets.QVBoxLayout(granules)          # the usual analysis page (V10), unchanged below
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)
        self.ftext = self.subtle('No folder selected')
        root.addWidget(self.ftext)
        nav = QtWidgets.QHBoxLayout()
        nav.addWidget(self.button('◀', lambda: self.step(-1), width=36))
        self.combo = QtWidgets.QComboBox()
        self.combo.setToolTip('Choose the image shown in both panels.')
        self.combo.activated.connect(lambda _: self.change_image())
        nav.addWidget(self.combo, 1)
        nav.addWidget(self.button('▶', lambda: self.step(1), width=36))
        nav.addWidget(self.button('File report', self.show_log))
        nav.addWidget(self.button('Maxima audit', self.show_audit))
        self.btn_clear = self.button('Clear', self.clear_dataset)
        self.btn_clear.setToolTip('Close the images of this page, as if none had been chosen. Nothing is deleted from the computer.')
        nav.addWidget(self.btn_clear)
        root.addLayout(nav)
        self.filetext = self.subtle('')
        root.addWidget(self.filetext)
        main = QtWidgets.QHBoxLayout()
        root.addLayout(main, 1)
        main.addWidget(self.sidebar())
        self.views, self.view_boxes = [], []
        for default in ('Original', 'Conservative'):
            col = QtWidgets.QVBoxLayout()
            box = QtWidgets.QComboBox()
            box.setToolTip(sg_tooltips.TIPS['View'])
            box.currentTextChanged.connect(lambda _: self.draw())
            col.addWidget(box)
            frame = QtWidgets.QFrame()
            frame.setObjectName('Viewport')
            fl = QtWidgets.QVBoxLayout(frame)
            fl.setContentsMargins(8, 8, 8, 8)
            view = ImageView(self)
            view.clicked.connect(self.view_click)
            view.panned.connect(self.draw_views_only)
            fl.addWidget(view)
            col.addWidget(frame, 1)
            main.addLayout(col, 1)
            self.views.append(view)
            self.view_boxes.append((box, default))
        # legend + info, settings of the run: one card under the images
        foot = card()
        fl = QtWidgets.QVBoxLayout(foot)
        fl.setContentsMargins(14, 8, 14, 10)
        fl.setSpacing(6)
        legend = QtWidgets.QHBoxLayout()
        self.swatches = QtWidgets.QWidget()
        self.swatches.setObjectName('Transparent')
        sl = QtWidgets.QHBoxLayout(self.swatches)
        sl.setContentsMargins(0, 0, 0, 0)
        for color, label, kind in LEGEND:
            sl.addWidget(self.swatch(color, kind))
            sl.addWidget(self.subtle(label))
            sl.addSpacing(8)
        legend.addWidget(self.swatches)
        legend.addStretch()
        self.hints = self.subtle('Drag: pan  ·  Click: recenter or edit  ·  Right-drag: pan  ·  Wheel: zoom')
        legend.addWidget(self.hints)
        legend.addWidget(self.button('⚙ Display…', self.display_dialog))
        fl.addLayout(legend)
        self.info = QtWidgets.QLabel('')
        self.info.setObjectName('Metric')
        self.info.setWordWrap(True)
        fl.addWidget(self.info)
        # export bar
        ex = QtWidgets.QHBoxLayout()
        ex.addWidget(self.tipped(QtWidgets.QLabel('Stress induction (optional):'), 'Stress induction (optional):'))
        self.method = QtWidgets.QComboBox()
        self.method.setMinimumWidth(200)
        self.fill_methods('Not specified')
        self.method.activated.connect(lambda _: self.other_method())
        self.last_method = 'Not specified'
        ex.addWidget(self.method)
        ex.addSpacing(12)
        ex.addWidget(self.tipped(QtWidgets.QLabel('QC images:'), 'QC images:'))
        self.qc = QtWidgets.QComboBox()
        self.qc.addItems(list(sg_v4.QC_MODES))
        ex.addWidget(self.qc)
        ex.addWidget(self.button('Experiment…', self.experiment_dialog))
        self.exp_label = self.subtle('Experiment not set')
        ex.addWidget(self.exp_label)
        ex.addStretch()
        fl.addLayout(ex)
        # bottom bar
        bottom = QtWidgets.QHBoxLayout()
        bottom.addWidget(self.tipped(QtWidgets.QLabel('Condition :'), 'Condition :'))
        self.cond = QtWidgets.QLineEdit()
        self.cond.setMaximumWidth(140)
        bottom.addWidget(self.cond)
        self.cond_btn = self.button('Conditions…', self.conditions_dialog)
        self.cond_btn.setToolTip(sg_tooltips.TIPS['Conditions…'])
        bottom.addWidget(self.cond_btn)
        bottom.addWidget(self.tipped(QtWidgets.QLabel('Experiment override:'), 'Experiment override:'))
        self.rep = QtWidgets.QLineEdit()
        self.rep.setMaximumWidth(110)
        bottom.addWidget(self.rep)
        bottom.addWidget(self.button('Save metadata', self.save_meta))
        self.independent = self.tipped(QtWidgets.QCheckBox('Independent experiments confirmed'), 'Independent experiments confirmed')
        bottom.addWidget(self.independent)
        bottom.addStretch()
        self.outputs_btn = self.button('Outputs: ' + sg_outputs.describe(self.out_choice) + ' …', self.outputs_dialog)
        self.outputs_btn.setToolTip(sg_tooltips.TIPS['Outputs'])
        bottom.addWidget(self.outputs_btn)
        self.copy_excel = self.tipped(QtWidgets.QCheckBox('Excel into each\ncondition folder'), 'Excel into each condition folder')
        self.copy_excel.setChecked(bool(load_cfg().get('copy_condition_excel', False)))
        self.copy_excel.toggled.connect(lambda on: save_cfg(copy_condition_excel=bool(on)))
        bottom.addWidget(self.copy_excel)
        self.runbtn = self.button('Run batch analysis', self.start_batch, accent=True)
        bottom.addWidget(self.runbtn)
        fl.addLayout(bottom)
        root.addWidget(foot)
        self.status = QtWidgets.QLabel('Choose your data folder.')
        self.status.setWordWrap(True)
        root.addWidget(self.status)
        self.menus()
        self.apply_display()
        self.set_mode(1)

    def set_mode(self, i):
        """Stack index: 0 = Cells (Cellpose), 1 = Granules (usual analysis), 2 = Full automatic, 3 = Microscope (.lif)."""
        if self.busy or any(getattr(getattr(self, p, None), 'busy', False) for p in ('cells_page', 'auto_page', 'lif_page')):
            i = self.stack.currentIndex()
        self.stack.setCurrentIndex(i)
        for b in self.mode_buttons:
            b.setChecked(b.page == i)
        self.btn_open.setVisible(i == 1)
        self.btn_several.setVisible(i == 1)

    def trust_npy(self):
        """Cellpose _seg.npy files are pickles: asked once per session (same question as when opening a dataset)."""
        if not self.ask_trusted or getattr(self, '_npy_trusted', False):
            return True
        self._npy_trusted = ask(self, 'Trusted files', 'Cellpose NPY files can execute code when loaded. '
                                                      'Confirm these are trusted files from your lab.')
        return self._npy_trusted

    def sidebar(self):
        wrap = card()
        wrap.setFixedWidth(340)
        lay = QtWidgets.QVBoxLayout(wrap)
        lay.setContentsMargins(12, 10, 12, 10)
        sec = QtWidgets.QLabel('ANALYSIS CONTROLS')
        sec.setObjectName('Section')
        lay.addWidget(sec)
        tabs = QtWidgets.QTabWidget()
        lay.addWidget(tabs, 1)
        self.v = {}

        def page(name):
            area = QtWidgets.QScrollArea()
            area.setWidgetResizable(True)
            area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)   # wrap, never cut text
            inner = QtWidgets.QWidget()
            l = QtWidgets.QVBoxLayout(inner)
            l.setAlignment(Qt.AlignmentFlag.AlignTop)
            area.setWidget(inner)
            tabs.addTab(area, name)
            return l

        def slide(l, label, k, lo, hi):
            row = QtWidgets.QHBoxLayout()
            row.addWidget(self.tipped(QtWidgets.QLabel(label), label))
            sp = QtWidgets.QSpinBox()
            sp.setRange(lo, hi)
            sp.setValue(DEFAULTS[k])
            row.addStretch()
            stepper(row, sp)
            l.addLayout(row)
            sl = QtWidgets.QSlider(Qt.Orientation.Horizontal)
            sl.setRange(lo, hi)
            sl.setValue(DEFAULTS[k])
            sl.valueChanged.connect(sp.setValue)
            sp.valueChanged.connect(sl.setValue)
            sp.valueChanged.connect(lambda _: self.on_view_setting() if k in ('zoom', 'bright') else self.schedule())
            l.addWidget(sl)
            self.v[k] = sp

        def spin(l, label, lo, hi, value, step=None):
            row = QtWidgets.QHBoxLayout()
            row.addWidget(self.tipped(QtWidgets.QLabel(label), label))
            row.addStretch()
            sp = QtWidgets.QDoubleSpinBox() if step else QtWidgets.QSpinBox()
            if step:
                sp.setDecimals(2)
                sp.setSingleStep(step)
            sp.setRange(lo, hi)
            sp.setValue(value)
            sp.valueChanged.connect(lambda _: self.schedule())
            stepper(row, sp)
            l.addLayout(row)
            return sp

        def stepper(row, sp):
            """Large − value + instead of the tiny arrows of the field."""
            sp.setButtonSymbols(QtWidgets.QAbstractSpinBox.ButtonSymbols.NoButtons)
            sp.setObjectName('Plain')
            sp.setAlignment(Qt.AlignmentFlag.AlignCenter)
            for text, f in (('−', sp.stepDown), (None, None), ('+', sp.stepUp)):
                if text is None:
                    row.addWidget(sp)
                    continue
                b = QtWidgets.QPushButton(text)
                b.setObjectName('Step')
                b.setAutoRepeat(True)
                b.setAutoRepeatDelay(350)
                b.setAutoRepeatInterval(60)
                b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                b.setToolTip('Decrease' if text == '−' else 'Increase')
                b.clicked.connect(f)
                row.addWidget(b)

        def check(l, label, tip=None):
            c = self.tipped(QtWidgets.QCheckBox(label), tip or label)
            c.toggled.connect(lambda _: self.schedule())
            l.addWidget(c)
            return c

        def note(l, text):
            n = QtWidgets.QLabel(text)
            n.setWordWrap(True)
            n.setObjectName('Subtle')
            l.addWidget(n)

        l = page('Detect')
        l.addWidget(self.tipped(QtWidgets.QLabel('Detection engine'), 'Detection engine'))
        self.engine = QtWidgets.QComboBox()
        self.engine.addItems(list(ENGINES))
        self.engine.activated.connect(lambda _: self.engine_changed())
        self.engine.currentTextChanged.connect(lambda _: self.schedule())
        l.addWidget(self.engine)
        l.addWidget(self.button('Connect Fiji installation…', self.connect_fiji))
        l.addWidget(self.button('Fiji reference settings', self.fiji_reference))
        note(l, 'For Fiji-matched prominence, connect Fiji and use Fiji native. Local uses different units.')
        slide(l, 'Prominence', 'prominence', 1, 255)
        slide(l, 'Min. raw intensity', 'count_min', 0, 255)
        slide(l, 'Min. local contrast', 'local_min', 0, 100)
        self.strict = check(l, 'Strict maxima (Fiji only)')
        self.peakedge = check(l, 'Exclude edge maxima')
        self.v['channel'] = spin(l, 'Channel if MERGED', 1, 9, DEFAULTS['channel'])
        l = page('Local')
        self.v['bg_radius'] = spin(l, 'Background radius (px)', 0, 40, DEFAULTS['bg_radius'])
        self.sigmin = spin(l, 'Min. spot sigma (px)', .3, 6, .7, .1)
        self.sigmax = spin(l, 'Max. spot sigma (px)', .3, 6, 2., .1)
        note(l, 'Local engine: radius 0 disables background subtraction; sigma controls spot scale.')
        l = page('Area')
        slide(l, 'Area threshold', 'threshold', 1, 255)
        slide(l, 'Min. area (pixels)', 'min_pixels', 1, 100)
        self.v['max_pixels'] = spin(l, 'Max. area (0 = off)', 0, 100000, 0)
        self.circ = spin(l, 'Min. circularity (0 = off)', 0, 1, 0., .05)
        self.corrected_area = check(l, 'Measure on corrected signal')
        self.reject_shape = check(l, 'Reject isolated shape failures\nfrom count too')
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.tipped(QtWidgets.QLabel('µm/pixel (blank = TIFF)'), 'µm/pixel (blank = TIFF)'))
        self.pix = QtWidgets.QLineEdit()
        self.pix.setMaximumWidth(90)
        self.pix.textChanged.connect(lambda _: self.schedule())
        row.addWidget(self.pix)
        l.addLayout(row)
        self.edge = check(l, 'Exclude border cells')
        l.addWidget(self.tipped(QtWidgets.QLabel('Optional separation method'), 'Optional separation method'))
        self.split_method = QtWidgets.QComboBox()
        self.split_method.addItems([NO_SPLIT, *SPLITS])
        self.split_method.setToolTip('Size method used in the results. The number of granules is the same with every '
                                     'method; only their area changes.')
        self.split_method.currentTextChanged.connect(self.split_method_changed)
        l.addWidget(self.split_method)
        note(l, 'Progressive: isolate all peaks at higher thresholds, then grow cores inside the original mask. '
                'Unresolved clusters stay unmeasured.')
        self.half_max = check(l, 'Half-max area (EXPERIMENTAL,\nextra workbook, Watershed only)')
        note(l, 'Area limits affect size by default. Shape count filter only rejects single-peak regions above the area '
                'threshold. Merged objects are not rejected by this filter.')
        l = page('View')
        slide(l, 'Linked zoom', 'zoom', 1, 8)
        slide(l, 'Brightness (%)', 'bright', 50, 400)
        self.contours = self.tipped(QtWidgets.QCheckBox('Cellpose outlines'), 'Cellpose outlines')
        self.points = self.tipped(QtWidgets.QCheckBox('Granule centers'), 'Granule centers')
        for c in (self.contours, self.points):
            c.setChecked(True)
            c.toggled.connect(lambda _: self.draw())
            l.addWidget(c)
        note(l, 'Display settings never change measurements.')
        l = page('Edit')
        sec2 = QtWidgets.QLabel('MANUAL REVIEW')
        sec2.setObjectName('Section')
        l.addWidget(sec2)
        self.editmode = QtWidgets.QComboBox()
        self.editmode.addItems(['Navigate', 'Add granule', 'Remove granule'])
        self.editmode.setToolTip(sg_tooltips.TIPS['Edit mode'])
        self.editmode.currentTextChanged.connect(lambda _: (self.update_cursor(), self.mode_label.setText(self.edit_mode())))
        l.addWidget(self.editmode)
        note(l, 'Navigate: click and drag either image.\nAdd/remove: click a spot. Right-drag pans in any mode. Edits are tied '
                'to this image, its mask and its automatic maxima: they stay active when only area or separation settings change.')
        row = QtWidgets.QHBoxLayout()
        row.addWidget(self.button('Undo', self.undo))
        row.addWidget(self.button('Clear image', self.clear_edits))
        l.addLayout(row)
        l.addWidget(self.button('Reapply valid points…', self.reapply_points))
        l.addWidget(self.button('Save corrections', self.save_edits))
        self.mode_label = QtWidgets.QLabel('Navigate')
        self.mode_label.setStyleSheet(f'color: {ACCENT};')
        lay.addWidget(self.mode_label)
        lay.addWidget(self.button('Reset settings', self.reset))
        self.split_method_changed()
        return wrap

    def menus(self):
        mb = self.menuBar()
        m = mb.addMenu('File')
        for text, f in (('Open dataset…', lambda: self.open_folder()), ('Open several folders…', self.open_folders),
                        ('Save metadata', self.save_meta), ('Save corrections', self.save_edits),
                        ('Save settings as preset…', self.save_preset), (None, None),
                        ('Run batch analysis…', self.start_batch), ('Open last results folder', self.open_last),
                        ('Open last Prism data project', lambda: self.open_last(True)), ('Exit', self.close)):
            m.addSeparator() if text is None else m.addAction(text, f)
        m = mb.addMenu('Experiment')
        m.addAction('Experiment Manager…', self.experiment_dialog)
        m.addAction('Merge previous experiments…', self.merge_previous)
        m = mb.addMenu('Analysis')
        m.addAction('Fiji reference settings', self.fiji_reference)
        m.addAction('Connect Fiji…', self.connect_fiji)
        m.addAction('Maxima audit…', self.show_audit)
        m.addAction('Calibration assistant…', self.calibration_assistant)
        m.addAction('Segment cells with Cellpose…', self.segment_cells)
        m.addSeparator()
        m.addAction('Reset settings', self.reset)
        m = mb.addMenu('View')
        for text, a, b in (('Original / Raw maxima', 'Original', 'Raw maxima'), ('Original / Threshold', 'Original', 'Threshold'),
                           ('Watershed / Progressive split', 'Watershed', 'Progressive split')):
            m.addAction(text, lambda a=a, b=b: (self.set_view(0, a), self.set_view(1, b)))
        m.addAction('Display…', self.display_dialog)
        m = mb.addMenu('Help')
        hover = m.addMenu('Hover help')
        group = QtGui.QActionGroup(self)
        now = load_cfg().get('tooltip_delay_ms', 3000)
        for label, ms in (('After 3 s', 3000), ('After 1.5 s', 1500), ('Off', 0)):
            act = hover.addAction(label, lambda ms=ms: self.set_tip_delay(ms))
            act.setCheckable(True)
            act.setChecked(ms == now)
            group.addAction(act)
        m.addAction('User guide', lambda: os.startfile(str(ASSETS / 'README.txt')) if os.name == 'nt' else None)
        m.addAction('About', lambda: QtWidgets.QMessageBox.information(
            self, 'About', 'SG Analyser Tomadi V10 | XULAB\nPySide6 interface. Same calculations as the '
                           'classic interface.\nResearch prototype.'))

    # ----- helpers
    def button(self, text, f, accent=False, width=None):
        b = QtWidgets.QPushButton(text)
        if accent:
            b.setObjectName('Accent')
        if width:
            b.setFixedWidth(width)
        b.clicked.connect(lambda: f())
        if text in sg_tooltips.TIPS:
            b.setToolTip(sg_tooltips.TIPS[text])
        return b

    def tipped(self, w, key):
        if key in sg_tooltips.TIPS:
            w.setToolTip(sg_tooltips.TIPS[key])
        return w

    def subtle(self, text):
        lab = QtWidgets.QLabel(text)
        lab.setObjectName('Subtle')
        return lab

    def swatch(self, color, kind):
        pm = QtGui.QPixmap(14, 14)
        pm.fill(Qt.GlobalColor.transparent)
        p = QtGui.QPainter(pm)
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        c = QtGui.QColor(color)
        if kind == 'box':
            p.fillRect(2, 2, 10, 10, c)
        elif kind == 'line':
            p.setPen(QtGui.QPen(c, 2))
            p.drawRect(2, 2, 10, 10)
        else:
            p.setPen(QtGui.QPen(c, 1.5))
            p.drawEllipse(3, 3, 8, 8)
        p.end()
        lab = QtWidgets.QLabel()
        lab.setPixmap(pm)
        return lab

    def set_tip_delay(self, ms):
        save_cfg(tooltip_delay_ms=ms)
        style = QtWidgets.QApplication.style()
        if isinstance(style, TipDelay):
            style.ms = ms

    def zoom(self):
        return self.v['zoom'].value()

    def zoom_by(self, k):
        self.v['zoom'].setValue(max(1, min(8, self.zoom() + k)))

    def edit_mode(self):
        return self.editmode.currentText()

    def update_cursor(self):
        name = {'Navigate': 'navigate', 'Add granule': 'add', 'Remove granule': 'remove'}[self.edit_mode()]
        path = ASSETS / (name + '.cur')
        cur = QtGui.QCursor(QtGui.QPixmap(str(path))) if path.is_file() and not QtGui.QPixmap(str(path)).isNull() else \
            QtGui.QCursor(Qt.CursorShape.OpenHandCursor if name == 'navigate' else Qt.CursorShape.CrossCursor)
        for v in getattr(self, 'views', []):
            v.setCursor(cur)

    def set_view(self, i, name):
        box = self.view_boxes[i][0]
        if box.findText(name) < 0:
            box.addItem(name)
        box.setCurrentText(name)

    def split_method_changed(self, *_):
        method = self.split_method.currentText()
        on = method == 'Watershed'
        self.half_max.setEnabled(on)
        if not on and self.half_max.isChecked():
            self.half_max.setChecked(False)
        if hasattr(self, 'view_boxes'):
            self.set_view(1, 'Conservative' if method == NO_SPLIT else method)
        self.schedule()

    def apply_display(self):
        p = self.display_prefs
        self.swatches.setVisible(p['legend'])
        self.hints.setVisible(p['hints'])
        for box, default in self.view_boxes:
            cur = box.currentText() or default
            vals = [x for x in sg_display.VIEWS if x in p['views']]
            if cur not in vals:
                vals.append(cur)
            box.blockSignals(True)
            box.clear()
            box.addItems(vals)
            box.setCurrentText(cur)
            box.blockSignals(False)
        self.show_info()

    def show_info(self):
        self.info.setText(sg_display.info_text(self.info_parts, self.display_prefs))

    def methods(self):
        custom = [m for m in load_cfg().get('custom_methods', []) if isinstance(m, str) and m not in sg_v4.METHODS]
        return [*sg_v4.METHODS, *custom, sg_v4.OTHER_METHOD]

    def fill_methods(self, current):
        self.method.blockSignals(True)
        self.method.clear()
        self.method.addItems(self.methods())
        if self.method.findText(current) < 0:
            self.method.insertItem(0, current)
        self.method.setCurrentText(current)
        self.method.blockSignals(False)

    def other_method(self):
        if self.method.currentText() != sg_v4.OTHER_METHOD:
            self.last_method = self.method.currentText()
            return
        name, ok = QtWidgets.QInputDialog.getText(self, 'Other technique', 'Stress induction / technique name (1-40 characters):')
        if not ok:
            self.fill_methods(self.last_method)
            return
        try:
            name = sg_v4.clean_method(name)
        except ValueError as e:
            QtWidgets.QMessageBox.critical(self, 'Other technique', str(e))
            self.fill_methods(self.last_method)
            return
        custom = [m for m in load_cfg().get('custom_methods', []) if isinstance(m, str)]
        if name not in sg_v4.METHODS and name not in custom:
            save_cfg(custom_methods=custom + [name])
        self.last_method = name
        self.fill_methods(name)

    # ----- settings (same order as the Tk interface)
    def settings(self):
        v = self.v
        pix = self.pix.text().strip()
        x = sg_v4.Settings(v['prominence'].value(), v['threshold'].value(), v['min_pixels'].value(), v['count_min'].value(),
                           v['channel'].value(), self.edge.isChecked(), self.split_method.currentText() != NO_SPLIT,
                           float(pix.replace(',', '.')) if pix else None, self.engine.currentText(), self.fiji_dir,
                           self.strict.isChecked(), self.peakedge.isChecked(), v['bg_radius'].value(), self.sigmin.value(),
                           self.sigmax.value(), v['local_min'].value(), self.corrected_area.isChecked(),
                           v['max_pixels'].value(), self.circ.value(), self.reject_shape.isChecked(),
                           self.split_method.currentText() if self.split_method.currentText() != NO_SPLIT else 'Watershed',
                           self.half_max.isChecked())
        return sg_v4.check_settings(x)

    def engine_changed(self):
        self.v['prominence'].setValue(3 if self.engine.currentText() == 'Local multiscale' else 30)
        if self.engine.currentText() == 'Fiji native' and not self.fiji_dir:
            self.connect_fiji()
        self.schedule()

    def fiji_reference(self):
        if self.busy:
            return
        if not self.fiji_dir:
            self.connect_fiji()
            return
        self.engine.setCurrentText('Fiji native')
        self.v['prominence'].setValue(30)
        self.v['count_min'].setValue(0)
        self.v['local_min'].setValue(0)
        for c in (self.strict, self.peakedge, self.reject_shape, self.edge, self.corrected_area):
            c.setChecked(False)
        self.split_method.setCurrentText(NO_SPLIT)
        self.schedule()

    def connect_fiji(self):
        if self.busy:
            return
        f = QtWidgets.QFileDialog.getExistingDirectory(self, 'Select Fiji.app installation folder')
        if not f:
            return
        try:
            import sg_detection as det
            exe, jar = det.find_fiji(f)
            a = np.zeros((21, 21), np.uint8)
            a[10, 10] = 200
            test = det.native_cached(a.tobytes(), a.shape, 30, False, False, exe, jar, Path(jar).stat().st_mtime)
            if (10, 10) not in test:
                raise RuntimeError('Native test did not return expected maximum.')
            self.fiji_dir = f
            save_cfg(fiji_dir=f)
            self.fiji_reference()
            QtWidgets.QMessageBox.information(self, 'Fiji connected', f'Native MaximumFinder smoke test passed.\n{Path(jar).name}\n'
                                              'Reference counting settings applied (prominence 30, optional count filters off).')
        except Exception as e:
            QtWidgets.QMessageBox.critical(self, 'Fiji connection failed', str(e))

    def reset(self):
        for k, val in DEFAULTS.items():
            self.v[k].setValue(val)
        self.pix.setText('')
        for c in (self.edge, self.strict, self.peakedge, self.corrected_area, self.reject_shape, self.half_max):
            c.setChecked(False)
        self.split_method.setCurrentText(NO_SPLIT)
        self.sigmin.setValue(.7)
        self.sigmax.setValue(2)
        self.circ.setValue(0)
        self.engine.setCurrentText('Fiji native')
        self.v['prominence'].setValue(30)
        self.set_view(0, 'Original')
        self.set_view(1, 'Conservative')
        self.schedule()

    # ----- dataset
    def identity(self, p):
        a_, b_ = p.signal.stat(), p.mask.stat()
        k = (p, a_.st_mtime_ns, a_.st_size, b_.st_mtime_ns, b_.st_size)
        if k not in self.ids_cache:
            self.ids_cache[k] = (sg_manifest.sha256(p.signal), sg_manifest.sha256(p.mask))
        return self.ids_cache[k]

    def resolver(self, p, key, s):
        ids = self.identity(p)
        return lambda fp, n: self.edits.resolve(key, *ids, fp, n, [sg_v4.signature(s)])

    def drop_dataset(self, paths):
        """Folders or images dropped on the Granules page: one folder opens as with Open dataset…, several as with
        Several folders… (images: their folders)."""
        if self.busy:
            return False
        folders = dropped_folders(paths)
        if not folders:
            return False
        if len(folders) == 1:
            return self.open_folder(str(folders[0]))
        import sg_winpick
        try:
            base = sg_winpick.common_root(folders)
        except ValueError as e:
            QtWidgets.QMessageBox.critical(self, 'Several folders', str(e))
            return False
        return self.open_folder(base, folders)

    def clear_dataset(self):
        """Back to 'no folder selected' on the Granules page. Files on disk are never touched."""
        if self.busy:
            return False
        if self.edits.has_any() and not ask(self, 'Clear', 'Close these images? Manual corrections not saved will be lost '
                                                           '(files on the computer are not deleted).'):
            return False
        self.folder, self.pp, self.log, self.meta, self.detections = None, [], [], {}, {}
        self.cache, self.d, self.current, self.preview_signature = {}, None, None, None
        self.ids_cache.clear()
        self.undo_stack.clear()
        self.edits = sg_corrections.Store()
        self.experiment = dict(exp.DEFAULT)
        self.combo.clear()
        self.cond.clear()
        self.rep.clear()
        self.ftext.setText('No folder selected')
        self.filetext.setText('')
        for v in self.views:
            v.set_image(None)
        self.info_parts = {}
        self.show_info()
        self.exp_label.setText('Experiment not set')
        self.update_badge()
        self.status.setText('No images open. Open a dataset or drop a folder here.')
        return True

    def open_folders(self):
        if self.busy:
            return
        import sg_winpick
        try:
            chosen = sg_winpick.pick_folders(int(self.winId()), initial=self.folder)
        except Exception:
            chosen = sg_winpick.pick_folders_fallback(
                lambda **k: QtWidgets.QFileDialog.getExistingDirectory(self, k.get('title', 'Folder')),
                lambda t, m: ask(self, t, m))
        if not chosen:
            return
        try:
            base = sg_winpick.common_root(chosen)
        except ValueError as e:
            QtWidgets.QMessageBox.critical(self, 'Several folders', str(e))
            return
        self.open_folder(base, None if len(chosen) == 1 else chosen)

    def open_folder(self, base=None, only=None, quiet=False):
        """quiet (V10.2, after the Cells page or in Full automatic): no question; the NPY trust was asked before and
        images without mask are not offered to Cellpose again. Returns True when the dataset is open."""
        if self.busy:
            return False
        if not quiet and self.edits.has_any() and not ask(self, 'Switch dataset', 'Switch dataset? Save corrections first if you want to keep them.'):
            return False
        f = base or QtWidgets.QFileDialog.getExistingDirectory(self, 'Folder containing TIFF and Cellpose masks')
        if not f:
            return False
        if not quiet and self.ask_trusted and not ask(self, 'Trusted files', 'Cellpose NPY files can execute code when loaded. '
                                                                             'Confirm these are trusted files from your lab.'):
            return False
        try:
            new = Path(f)
            p, l = sg_v4.scan(new, only)
            dets = sg_v4.detect_conditions(new, p)
            mm = sg_v4.get_meta(new, p, detections=dets)
            if not quiet and self.offer_cellpose(new, only):
                return False                             # images without a cell mask: segmented first, then reopened
            if not p:
                if quiet:
                    self.log = l
                    return False
                QtWidgets.QMessageBox.critical(self, 'No pairs', 'No valid pairs. See file report.')
                self.log = l
                self.show_log()
                return False
            self.folder, self.pp, self.log, self.meta, self.cache, self.current, self.d = new, p, l, mm, {}, None, None
            self.detections = dict(dets)
            self.update_badge()
            self.ids_cache.clear()
            self.undo_stack.clear()
            self.experiment = sg_v4.load_experiment(new)
            self.independent.setChecked(False)
            self.exp_label.setText(self.experiment.get('id') or 'Experiment not set')
            self.fill_methods(sg_v4.method_from_folder(new))
            self.last_method = self.method.currentText()
            self.edits = sg_corrections.Store.load(new / sg_corrections.FILENAME)
            if self.edits.notes:
                QtWidgets.QMessageBox.information(self, 'Manual corrections', '\n'.join(self.edits.notes) +
                                                  '\nCorrections made with the current settings are converted automatically. '
                                                  'Others stay inactive until you use "Reapply valid points".')
            self.combo.clear()
            self.combo.addItems([f'{i + 1:03d} | {x.signal.relative_to(new).as_posix()}' for i, x in enumerate(p)])
            self.combo.setCurrentIndex(0)
            ignored = sum(x.startswith(('IGNORE', 'AMBIGUOUS')) for x in l)
            self.ftext.setText((f'{len(only)} folders in {new}: ' + ', '.join(Path(o).name for o in only) if only else str(new))
                               + f' — {len(p)} pairs found / {ignored} ignored or ambiguous entries')
            self.change_image()
            return True
        except Exception as e:
            if quiet:
                self.log = [f'ERROR | {e}']
                return False
            QtWidgets.QMessageBox.critical(self, 'Error', str(e))
            return False

    def show_log(self):
        dlg = QtWidgets.QDialog(self)
        dlg.setWindowTitle('File scan report')
        dlg.resize(1000, 500)
        t = QtWidgets.QPlainTextEdit('\n'.join(self.log))
        t.setReadOnly(True)
        QtWidgets.QVBoxLayout(dlg).addWidget(t)
        dlg.show()

    def store_current(self):
        if self.current is not None and self.cond.text().strip():
            new = ' '.join(self.cond.text().split())
            if self.current in self.detections and new != self.meta.get(self.current, ('',))[0]:
                self.detections[self.current] = sg_conditions.Detection(new, 'manual', 'typed')
            self.meta[self.current] = (new, self.rep.text().strip())
            self.update_badge()

    def change_image(self):
        if self.busy or self.combo.currentIndex() < 0 or not self.pp:
            return
        self.store_current()
        p = self.pp[self.combo.currentIndex()]
        self.current = p.signal.relative_to(self.folder).as_posix()
        self.cond.setText(self.meta[self.current][0])
        self.rep.setText(self.meta[self.current][1])
        self.center[:] = [.5, .5]
        self.filetext.setText(f'Well / photo: {" / ".join(exp.well_photo(self.current)) or "unknown"}  |  Signal : {p.signal.name}  '
                              f'|  Mask: {p.mask.name}  |  '
                              f'{"G3BP1 only" if p.source == "g3bp1" else "selectable channel if multichannel"}')
        self.d = None
        self.refresh()

    def step(self, n):
        if self.busy or not self.pp:
            return
        self.combo.setCurrentIndex((self.combo.currentIndex() + n) % len(self.pp))
        self.change_image()

    # ----- preview
    def schedule(self):
        if self.busy or not self.pp or not hasattr(self, 'preview_timer'):
            return
        self.preview_timer.start()

    def refresh(self):
        if self.busy or not self.pp or self.combo.currentIndex() < 0:
            return
        try:
            s = self.settings()
            p = self.pp[self.combo.currentIndex()]
            key = (p, s.channel, s.pixel_um)
            if key not in self.cache:
                if len(self.cache) > 6:
                    self.cache.clear()
                self.cache[key] = sg_v4.load(p, s)
            a, m, sx, sy = self.cache[key]
            self.d = sg_v4.compute(a, m, sx, sy, s, self.current, resolve=self.resolver(p, self.current, s))
            self.preview_signature = sg_v4.signature(s)
            q0, q1, q2 = [z[-1] for z in self.d['results'][:3]]
            self.info_parts = {'cells': f"{q0['cells']} cells", 'maxima': f"{len(self.d['raw_peaks'])} raw maxima → {q0['count']} counted",
                               'isolated': f"Isolated: {q0['measured']}", 'watershed': f"Watershed: {q1['measured']}",
                               'progressive': f"Progressive: {q2['measured']}", 'calibration': f'{sx:.4f} × {sy:.4f} µm/pixel'}
            self.show_info()
            cs = self.d['corrections_status']
            self.status.setText('Preview ready. Shared settings apply to all images.' + ('' if cs == 'None' else ' Manual corrections: ' + cs +
                                ('. Use "Reapply valid points" to carry them over.' if cs.startswith('Inactive') else '.')))
        except Exception as e:
            self.d = None
            self.info.setText('')
            self.status.setText('Preview failed: ' + str(e))
        self.draw()

    def on_view_setting(self):
        self.draw()

    def draw(self):
        if not hasattr(self, 'views'):
            return
        if self.render_source is not self.d:
            self.render_cache.clear()
            self.render_source = self.d
        for view, (box, _) in zip(self.views, self.view_boxes):
            if self.d is None:
                view.set_image(None)
                continue
            rk = (box.currentText() or 'Original', self.contours.isChecked(), self.points.isChecked(), self.v['bright'].value() / 100)
            if rk not in self.render_cache:
                if len(self.render_cache) >= 8:
                    self.render_cache.clear()
                self.render_cache[rk] = to_qimage(sg_v4.render(self.d, *rk))
            view.image = self.render_cache[rk]
            view.update()

    def draw_views_only(self):
        for v in self.views:
            v.update()

    # ----- manual corrections (same rules as the Tk interface)
    def view_click(self, px, py):
        if self.busy or not self.d:
            return
        if self.edit_mode() == 'Navigate':
            self.center[:] = [px, py]
            self.draw_views_only()
            return
        s = self.settings()
        if self.preview_signature != sg_v4.signature(s):
            self.status.setText('Wait until preview is updated before editing.')
            return
        d = self.d
        H, W = d['m'].shape
        yy, xx = min(H - 1, int(py * H)), min(W - 1, int(px * W))
        pt = [yy, xx]
        ed = self.edits.entry_for_edit(self.current, *self.identity(self.pp[self.combo.currentIndex()]), d['auto_fingerprint'],
                                       len(d['auto_peaks']))
        prev = copy.deepcopy({'add': ed['add'], 'remove': ed['remove']})
        existing = np.asarray([[g[3], g[2]] for g in d['results'][0][1]], dtype=int).reshape(-1, 2)
        auto = set(map(tuple, d['auto_peaks']))
        if self.edit_mode() == 'Add granule':
            if d['m'][yy, xx] == 0 or int(d['m'][yy, xx]) not in {r[1] for r in d['results'][0][0]}:
                self.status.setText('Click inside an included cell.')
                return
            if pt in ed['remove']:
                ed['remove'].remove(pt)
            elif tuple(pt) not in auto and pt not in ed['add']:
                ed['add'].append(pt)
        else:
            if not len(existing):
                return
            dist = np.sum((existing - [yy, xx]) ** 2, axis=1)
            k = np.argmin(dist)
            if dist[k] > 16:
                self.status.setText('No maximum within 4 pixels. Zoom closer.')
                return
            pt = existing[k].tolist()
            if pt in ed['add']:
                ed['add'].remove(pt)
            elif pt not in ed['remove']:
                ed['remove'].append(pt)
        if {'add': ed['add'], 'remove': ed['remove']} != prev:
            self.edits.touch(ed)
            self.undo_stack.append((self.current, d['auto_fingerprint'], prev))
            self.refresh()

    def undo(self):
        if self.busy or self.current is None or self.d is None:
            return
        key = (self.current, self.d['auto_fingerprint'])
        i = next((i for i in range(len(self.undo_stack) - 1, -1, -1) if self.undo_stack[i][:2] == key), None)
        if i is not None:
            k, fp, prev = self.undo_stack.pop(i)
            e = self.edits.find(k, *self.identity(self.pp[self.combo.currentIndex()]), fp)
            if e is not None:
                e['add'], e['remove'] = prev['add'], prev['remove']
                self.edits.touch(e)
            self.refresh()

    def clear_edits(self):
        if self.busy or self.current is None:
            return
        if ask(self, 'Clear corrections', 'Clear ALL corrections of this image (every detection, including entries from a V7 file)?'):
            self.edits.clear(self.current)
            self.undo_stack[:] = [u for u in self.undo_stack if u[0] != self.current]
            self.refresh()

    def reapply_points(self):
        if self.busy or self.d is None or self.current is None:
            return
        if self.preview_signature != sg_v4.signature(self.settings()):
            self.status.setText('Wait until preview is updated.')
            return
        ids = self.identity(self.pp[self.combo.currentIndex()])
        fp = self.d['auto_fingerprint']
        src = self.edits.inactive_sources(self.current, *ids, fp)
        if not src:
            QtWidgets.QMessageBox.information(self, 'Reapply valid points', 'This image has no inactive corrections.')
            return
        try:
            _, r = self.edits.reapply(self.current, src[0], *ids, fp, self.d['auto_peaks'], self.d['m'], dry_run=True)
        except ValueError as e:
            QtWidgets.QMessageBox.warning(self, 'Reapply valid points', str(e))
            return
        kind, ref = src[0]
        what = ('the V7 corrections file (original settings unknown)' if kind == 'legacy' else f"the correction saved {ref['modified']}" +
                (' on a DIFFERENT image or mask file' if (ref['signal_sha256'], ref['mask_sha256']) != tuple(ids) else ''))
        more = f'\n({len(src) - 1} older inactive correction(s) are not used.)' if len(src) > 1 else ''
        if not ask(self, 'Reapply valid points', f"Copy the still-valid points of {what} onto the current detection?\n\n"
                   f"Removals kept: {r['removals kept']} (dropped: {r['removals dropped']}, maximum no longer detected)\n"
                   f"Additions kept: {r['additions kept']} (dropped: {r['additions dropped']}, already detected or outside cells)"
                   f"{more}\n\nThe original correction is kept unchanged. Review the image afterwards."):
            return
        self.edits.reapply(self.current, src[0], *ids, fp, self.d['auto_peaks'], self.d['m'])
        self.refresh()

    def save_edits(self):
        if self.folder is None or self.busy:
            return
        try:
            path = self.folder / sg_corrections.FILENAME
            self.edits.save(path)
            self.status.setText('Corrections saved: ' + str(path))
        except Exception as e:
            QtWidgets.QMessageBox.critical(self, 'Save failed', str(e))

    # ----- metadata, conditions, experiment, outputs
    def save_meta(self):
        if self.busy or self.folder is None:
            return
        self.store_current()
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, 'Save conditions', str(self.folder / 'conditions.csv'), 'CSV (*.csv)')
        if path:
            sg_v4.old.write_csv(Path(path), ['Image', 'Condition', 'Replicate'], [[k, *vv] for k, vv in self.meta.items()])
            self.status.setText('Metadata saved: ' + path)

    def update_badge(self):
        n = len(sg_conditions.blocking(self.detections))
        t = sum(d.status == 'typo' for d in self.detections.values())
        self.cond_btn.setText(f'⚠ Conditions: {n} image(s) to check' if n else 'Conditions…' + (f' ({t} typo corrected)' if t else ''))
        if n:
            self.glow_timer.start()
            self.glow()
        else:
            self.glow_timer.stop()
            self.cond_btn.setStyleSheet('')

    def glow(self):
        self.glow_on ^= 1
        bg, fg = (ORANGE, BG) if self.glow_on else (ORANGE_DIM, '#ffe2c4')
        self.cond_btn.setStyleSheet(f'background: {bg}; color: {fg}; font-weight: 700; border-color: {ORANGE};')

    def conditions_dialog(self):
        if self.busy or self.folder is None:
            return
        self.store_current()
        dlg = ConditionsDialog(self, self.detections, self.meta, sg_v4.condition_aliases())
        if dlg.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return
        for spelling, name in dlg.remember:
            aliases = load_cfg().get('condition_aliases', {})
            aliases = aliases if isinstance(aliases, dict) else {}
            aliases[sg_conditions.norm(spelling)] = name
            save_cfg(condition_aliases=aliases)
        for k, v in dlg.changes.items():
            self.detections[k] = sg_conditions.Detection(v, 'manual', self.detections[k].source)
            self.meta[k] = (v, self.meta[k][1])
        if self.current in self.meta:
            self.cond.setText(self.meta[self.current][0])
        self.update_badge()
        self.status.setText(f'Conditions applied ({len(dlg.changes)} image(s) changed).' if dlg.changes else 'Conditions unchanged.')

    def experiment_dialog(self):
        if self.busy:
            return
        dlg = ExperimentDialog(self, self.experiment, sorted({c for c, _ in self.meta.values()}))
        if dlg.exec() != QtWidgets.QDialog.DialogCode.Accepted or dlg.result_ is None:
            return
        new = dlg.result_
        try:
            if self.folder:
                (self.folder / 'tomadi_experiment.json').write_text(json.dumps(new, indent=2), encoding='utf-8')
        except Exception as e:
            QtWidgets.QMessageBox.critical(self, 'Experiment', str(e))
            return
        self.experiment.update(new)
        self.exp_label.setText(new['id'] or 'Experiment not set')

    def saved_outputs(self):
        try:
            return sg_outputs.clean(load_cfg().get('outputs', sg_outputs.ALL))
        except (ValueError, TypeError):
            return sg_outputs.ALL

    def outputs_dialog(self):
        if self.busy:
            return
        prof = load_cfg().get('output_profiles', {})
        prof = {n: v for n, v in prof.items() if isinstance(v, list)} if isinstance(prof, dict) else {}
        dlg = OutputsDialog(self, self.out_choice, prof)
        if dlg.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return
        self.out_choice = sg_outputs.clean(dlg.keys())
        self.outputs_btn.setText('Outputs: ' + sg_outputs.describe(self.out_choice) + ' …')
        save_cfg(outputs=list(self.out_choice), output_profiles={n: list(v) for n, v in dlg.profiles.items()})

    def save_preset(self):
        if self.busy:
            return
        try:
            x = self.settings()
        except Exception as e:
            QtWidgets.QMessageBox.critical(self, 'Settings', str(e))
            return
        path, _ = QtWidgets.QFileDialog.getSaveFileName(self, 'Save settings as preset',
                                                        str((self.folder or Path.home()) / 'tomadi_preset.json'), 'Tomadi preset (*.json)')
        if not path:
            return
        import dataclasses
        import sg_preset
        try:
            sg_preset.save(path, dataclasses.replace(x, fiji_dir=''), self.method.currentText(), self.qc.currentText(),
                           self.independent.isChecked(), self.experiment)
        except Exception as e:
            QtWidgets.QMessageBox.critical(self, 'Preset', str(e))
            return
        self.status.setText('Preset saved: ' + path)

    def display_dialog(self):
        dlg = DisplayDialog(self, self.display_prefs)
        if dlg.exec() == QtWidgets.QDialog.DialogCode.Accepted and dlg.result_:
            self.display_prefs = dlg.result_
            save_cfg(display=dlg.result_)
            self.apply_display()

    def show_audit(self):
        if self.d is None or self.busy:
            return
        s = self.settings()
        if self.preview_signature != sg_v4.signature(s):
            QtWidgets.QMessageBox.warning(self, 'Audit', 'Wait for the preview to update.')
            return
        AuditDialog(self, self.d, s).show()

    def calibration_assistant(self):
        if self.busy:
            return
        if not self.pp:
            QtWidgets.QMessageBox.information(self, 'Calibration', 'Open a dataset first.')
            return
        import sg_calibration_qt

        def apply(p, i):
            self.v['prominence'].setValue(p)
            self.v['count_min'].setValue(i)
            self.status.setText(f'Calibration applied: prominence {p}, min. raw intensity {i} (report: tomadi_calibration.json).')
        self.store_current()
        self.calibration = sg_calibration_qt.Assistant(self, self.folder, self.pp, self.meta, self.settings, apply, sg_v4.load)
        self.calibration.show()

    def offer_cellpose(self, new, only, asked=False):
        """Optional Cellpose (sg_cellpose): segments the images without a cell mask. True if a segmentation started."""
        try:
            import sg_cellpose
            todo = sg_cellpose.missing(new, only)
        except Exception:
            return False
        if not todo:
            if asked:
                QtWidgets.QMessageBox.information(self, 'Cellpose', 'Every image of this dataset already has a cell mask.')
            return False
        dlg = CellposeDialog(self, todo, sg_cellpose.available())
        if dlg.exec() != QtWidgets.QDialog.DialogCode.Accepted or dlg.cfg is None:
            return False
        cfg = dlg.cfg
        self.busy = True
        self.runbtn.setEnabled(False)
        self.status.setText('Cellpose: loading the model (first use downloads it, about 1 GB)…')

        def worker():
            try:
                rec = sg_cellpose.run(new, todo, cfg, progress=lambda i, n, msg: self.q.put(('progress', msg)))
                self.q.put(('cellpose', (new, only, rec)))
            except Exception:
                self.q.put(('error', traceback.format_exc()))
        threading.Thread(target=worker, daemon=True).start()
        self.poll_timer.start()
        return True

    def segment_cells(self):
        """Analysis menu: the Cells page, with the open dataset's folders already listed."""
        if self.busy:
            return
        self.set_mode(0)
        if self.folder is not None and not self.cells_page.sources.folders:
            self.cells_page.sources.add([self.folder])

    def merge_previous(self):
        if self.busy:
            return
        flt = 'Experiment data (Experiment_data_*.json);;JSON (*.json)'
        paths, _ = QtWidgets.QFileDialog.getOpenFileNames(self, 'Select Tomadi Experiment_data JSON archives (V7 to V10, Technical_data)', '', flt)
        if not paths:
            return
        paths = list(paths)
        while ask(self, 'Add experiments', f'{len(paths)} archive(s) selected. Add archives from another results folder?'):
            extra, _ = QtWidgets.QFileDialog.getOpenFileNames(self, 'Add experiment archives', '', flt)
            if not extra:
                break
            paths.extend(extra)
        target = QtWidgets.QFileDialog.getExistingDirectory(self, 'Destination for merged comparison')
        if not target:
            return
        e = self.experiment
        warn = exp.merge_warning(paths, e)
        box = QtWidgets.QMessageBox(QtWidgets.QMessageBox.Icon.Question, 'Confirm experimental design',
                                    f"Selected design: {e['design']} / {e['test']} / {e['comparisons']}.\n" + (warn + '\n\n' if warn else '') +
                                    'Are the distinct experiment IDs truly independent biological experiments?\n'
                                    'Yes = enable eligible tests; No = descriptive only; Cancel = stop.',
                                    QtWidgets.QMessageBox.StandardButton.Yes | QtWidgets.QMessageBox.StandardButton.No |
                                    QtWidgets.QMessageBox.StandardButton.Cancel, self)
        answer = box.exec()
        if answer == QtWidgets.QMessageBox.StandardButton.Cancel:
            return
        choice = answer == QtWidgets.QMessageBox.StandardButton.Yes
        snapshot = dict(e)
        self.busy = True
        self.runbtn.setEnabled(False)
        self.status.setText('Combining experiment archives…')

        def worker():
            try:
                self.q.put(('merged', exp.merge(paths, target, snapshot, choice)))
            except Exception:
                self.q.put(('error', traceback.format_exc()))
        threading.Thread(target=worker, daemon=True).start()
        self.poll_timer.start()

    # ----- batch (same checks, same order as the Tk interface)
    def start_batch(self, output_folder=None, auto=None):
        """auto (V10.2, Full automatic): dict with what was chosen at the start; no question is asked, a check that would
        need one stops the run and is reported (auto['finish'](message))."""
        if self.busy or not self.pp:
            return
        self.store_current()
        blocked = sg_conditions.blocking(self.detections)
        if blocked and auto:
            auto['finish'](f'{len(blocked)} image(s) have no recognised condition: run stopped before counting.')
            return
        if blocked:
            QtWidgets.QMessageBox.warning(self, 'Conditions to check', f'{len(blocked)} image(s) have no recognised condition, e.g.\n' +
                                          '\n'.join(f'{k}: {self.detections[k].note}' for k in blocked[:6]) +
                                          '\n\nChoose their condition in the Conditions table (orange rows).')
            self.conditions_dialog()
            return
        try:
            s = self.settings()
        except Exception as e:
            QtWidgets.QMessageBox.critical(self, 'Settings', str(e))
            return
        if not auto and (self.d is None or self.preview_signature != sg_v4.signature(s)):
            QtWidgets.QMessageBox.critical(self, 'Preview required', 'Wait for a successful preview with the selected settings.')
            return
        report = []
        if self.edits.has_any() and not auto:
            self.status.setText('Checking manual corrections…')
            QtWidgets.QApplication.processEvents()
            cache = self.cache
            report = sg_v4.inactive_corrections(self.folder, self.pp, s, self.edits,
                                                loader=lambda p, s_: cache[(p, s_.channel, s_.pixel_um)] if (p, s_.channel, s_.pixel_um) in cache else sg_v4.load(p, s_),
                                                identity=self.identity)
            self.status.setText('')
        if report and not ask(self, 'Inactive corrections', f'{len(report)} image(s) have corrections that will NOT be applied:\n\n' +
                              '\n'.join(report[:15]) + ('\n…' if len(report) > 15 else '') +
                              '\n\nOpen an image and use "Reapply valid points" to carry its corrections over. Continue without them?'):
            return
        self.store_current()
        f = output_folder or QtWidgets.QFileDialog.getExistingDirectory(self, 'Output folder')
        if not f:
            return
        group_counts = sg_v4.condition_counts(self.meta)
        method = self.method.currentText()
        hints = sg_v4.stress_hints(self.folder, self.pp)
        if len(hints) > 1 and auto:
            auto['finish']('Both Heat Shock and arsenite appear in the file paths: analyse them separately. Run stopped before counting.')
            return
        if len(hints) > 1:
            QtWidgets.QMessageBox.warning(self, 'Mixed stress methods', 'Both Heat Shock and arsenite appear in the file paths. Please '
                                          'analyze them in separate runs to avoid mixing controls.')
            return
        if hints and method != 'Not specified' and method not in hints and not auto:
            if not ask(self, 'Stress method', 'The selected stress method differs from the file names. Continue with the selected label?'):
                return
        group_text = ', '.join(f'{c}: {n} image(s)' for c, n in sorted(group_counts.items()))
        w_ = exp.design_warning(sorted(group_counts), self.experiment, sg_v4.experiment_count(self.meta, self.experiment))
        if not auto and not ask(self, 'Confirm', f'Analyze {len(self.pp)} images with shared settings?\nConditions: {group_text}\n'
                   f'Stress induction: {method}\nMode: ' + (s.split_method + ' (surfaces estimated)' if s.split else 'Conservative') +
                   '\nResults are provisional.' + ('\n\n' + w_ if w_ and self.independent.isChecked() else '')):
            return
        rid = sg_v4.run_id(method)
        out = Path(f) / ('SG_V10_' + rid)
        data = (self.folder, list(self.pp), out, s, dict(self.meta), list(self.log), self.independent.isChecked(), self.edits.copy())
        kw = dict(method=method, runid=rid, qc_mode=self.qc.currentText(), experiment=dict(self.experiment), outputs=self.out_choice)
        copy_excel = self.copy_excel.isChecked() and 'condition_workbooks' in self.out_choice
        self.busy = True
        self.auto = auto
        self.runbtn.setEnabled(False)
        self.status.setText('Analysis running…')

        def worker():
            try:
                r = sg_v4.batch(*data, progress=lambda x: self.q.put(('progress', x)), **kw)
                if copy_excel:                       # V10.3 option: a copy of each condition workbook next to its images
                    copied, notes = sg_outputs.copy_to_condition_folders(out, data[0], data[1], data[4], method, rid)
                    self.q.put(('progress', f'{len(copied)} workbook(s) copied into the condition folders.'
                                + (' ' + ' '.join(notes) if notes else '')))
                    self.copied_notes = (copied, notes)
                self.q.put(('done', (out, r)))
            except Exception:
                self.q.put(('error', traceback.format_exc()))
        threading.Thread(target=worker, daemon=True).start()
        self.poll_timer.start()

    def poll(self):
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == 'progress':
                    self.status.setText(str(val))
                    if getattr(self, 'auto', None):
                        self.auto['progress'](str(val))
                    continue
                self.poll_timer.stop()
                self.busy = False
                self.runbtn.setEnabled(True)
                auto, self.auto = getattr(self, 'auto', None), None
                if auto:
                    if kind == 'done':
                        out, (n, c, e) = val
                        self.last_output = out
                        self.status.setText(f'Complete: {out}')
                        auto['finish'](None, out=out, counts=(n, c, e))
                    else:
                        self.status.setText('Batch failed')
                        auto['finish']('Granule counting failed:\n' + str(val))
                    self.change_image()
                    return
                if kind == 'done':
                    out, (n, c, e) = val
                    self.last_output = out
                    self.status.setText(f'Complete: {out}')
                    reports = [p for p in out.glob('*.xlsx') if not p.name.startswith('Global_Comparison_')]
                    if ask(self, 'Results', f'{n} cells, {c} maxima, {e} failed image(s).\n{len(reports)} condition workbook(s).\n{out}\n'
                           'Open ' + ('the condition workbook?' if len(reports) == 1 else 'the results folder?')):
                        target = reports[0] if len(reports) == 1 else out
                        if os.name == 'nt':
                            os.startfile(str(target))
                elif kind == 'cellpose':
                    import sg_cellpose
                    new, only, rec = val
                    self.status.setText('Cellpose finished.')
                    QtWidgets.QMessageBox.information(self, 'Cellpose', sg_cellpose.summary(rec))
                    self.open_folder(new, only)
                    return
                elif kind == 'merged':
                    self.last_output = val
                    self.status.setText(f'Merged results: {val}')
                    QtWidgets.QMessageBox.information(self, 'Merged results', str(val))
                    if os.name == 'nt':
                        os.startfile(str(val))
                else:
                    self.status.setText('Batch failed')
                    QtWidgets.QMessageBox.critical(self, 'Error', val)
                self.change_image()
                return
        except queue.Empty:
            pass

    def open_last(self, prism=False):
        if self.last_output is None:
            QtWidgets.QMessageBox.information(self, 'Results', 'Run an analysis first.')
            return
        target = next((self.last_output / 'Prism').glob('*.pzfx'), self.last_output / 'Prism') if prism else self.last_output
        if os.name == 'nt':
            os.startfile(str(target))

    def closeEvent(self, e):
        if self.busy or self.cells_page.busy or self.auto_page.busy or self.lif_page.busy:
            QtWidgets.QMessageBox.warning(self, 'Analysis running', 'Wait for the batch to finish before closing.')
            e.ignore()
            return
        if self.edits.has_any() and not ask(self, 'Close', 'Close the application? Unsaved manual corrections will be lost.'):
            e.ignore()
            return
        e.accept()


def app():
    a = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    delay = load_cfg().get('tooltip_delay_ms', 3000)
    a.setStyle(TipDelay(delay))
    a.setStyleSheet(style())
    if not hasattr(a, '_wheel_guard'):
        a._wheel_guard = WheelGuard(a)
        a.installEventFilter(a._wheel_guard)
    return a


class WheelGuard(QtCore.QObject):
    """The mouse wheel never changes a value field, a list or a slider: passing over one while scrolling must not
    change a setting. The wheel scrolls the panel underneath instead. Values change by typing, the − / + buttons,
    the arrows or the slider handle."""
    GUARDED = (QtWidgets.QAbstractSpinBox, QtWidgets.QComboBox, QtWidgets.QSlider)

    def eventFilter(self, obj, event):
        if event.type() == QtCore.QEvent.Type.Wheel and isinstance(obj, self.GUARDED):
            w = obj.parentWidget()
            while w is not None and not isinstance(w, QtWidgets.QAbstractScrollArea):
                w = w.parentWidget()
            if w is not None:
                QtWidgets.QApplication.sendEvent(w.verticalScrollBar(), event)
            return True
        return False


class TipDelay(QtWidgets.QProxyStyle):
    """Hover help after the delay chosen in the classic interface (3 s by default, 0 = off)."""
    def __init__(self, ms):
        super().__init__('Fusion')
        self.ms = ms

    def styleHint(self, hint, option=None, widget=None, data=None):
        if hint == QtWidgets.QStyle.StyleHint.SH_ToolTip_WakeUpDelay:
            return self.ms if self.ms else 10 ** 8
        return super().styleHint(hint, option, widget, data)


def main(splash=None):
    a = app()
    if splash is not None:
        splash.step('Preparing the interface…', 85)
    w = MainWindow()
    w.show()
    if splash is not None:
        splash.finish(w)
    QtCore.QTimer.singleShot(150, w.open_folder)
    return a.exec()


if __name__ == '__main__':
    raise SystemExit(main())
