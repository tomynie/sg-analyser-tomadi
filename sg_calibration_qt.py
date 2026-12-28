"""Calibration assistant, PySide6 window (V10). Same steps, same rules and same engine as sg_calibration_ui (Tk):
zones and checks come from sg_calibration; clicks follow sg_calibration.mark; the picture from sg_calibration.zone_view.
See docs/CALIBRATION.md.
"""
import os
import queue
import threading

from PySide6 import QtCore, QtGui, QtWidgets
from PySide6.QtCore import Qt

import sg_calibration as cal
import sg_detection as det

VIEW = 560
GREY, GREEN, CYAN, ORANGE = '#9aafc7', '#4fd69c', '#60e2ef', '#ff9d3c'


def ask(parent, title, text):
    return QtWidgets.QMessageBox.question(parent, title, text) == QtWidgets.QMessageBox.StandardButton.Yes


class ZoneCanvas(QtWidgets.QWidget):
    def __init__(self, assistant):
        super().__init__()
        self.a = assistant
        self.setFixedSize(VIEW, VIEW)
        self.setCursor(Qt.CursorShape.CrossCursor)

    def paintEvent(self, e):
        a = self.a
        p = QtGui.QPainter(self)
        if not a.zones:
            return
        z = a.zones[a.k]
        img, rng = a.get(z.image)[0], a.get(z.image)[2]
        pic = cal.zone_view(img, z, rng, a.bright.value() / 10)
        qi = QtGui.QImage(pic.tobytes(), pic.shape[1], pic.shape[0], pic.shape[1], QtGui.QImage.Format.Format_Grayscale8)
        p.drawImage(QtCore.QRectF(0, 0, VIEW, VIEW), qi)
        f = a.scale()
        e_ = cal.CONTEXT * f
        p.setPen(QtGui.QPen(QtGui.QColor('#3d5a75'), 1))
        p.drawRect(QtCore.QRectF(e_, e_, VIEW - 2 * e_, VIEW - 2 * e_))
        if not a.rings.isChecked():
            return
        p.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        oy, ox = a.origin(z)
        truth = {tuple(t) for t in z.truth}
        cand = {tuple(c) for c in z.candidates}
        r = f * 1.6
        for (y, x) in cand | truth:
            c = QtCore.QPointF((x - ox + .5) * f, (y - oy + .5) * f)
            if (y, x) in truth:
                color = QtGui.QColor(GREEN if (y, x) in cand else CYAN)
                p.setPen(QtGui.QPen(color, 2.5))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(c, r, r)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(color)
                p.drawEllipse(c, 2, 2)
            else:
                pen = QtGui.QPen(QtGui.QColor(GREY), 1, Qt.PenStyle.DashLine)
                p.setPen(pen)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(c, r, r)

    def mousePressEvent(self, e):
        a = self.a
        z = a.zones[a.k]
        f = a.scale()
        oy, ox = a.origin(z)
        pos = e.position()
        if cal.mark(z, pos.y() / f + oy - .5, pos.x() / f + ox - .5, e.button() == Qt.MouseButton.RightButton):
            a.redraw()


class Assistant(QtWidgets.QDialog):
    def __init__(self, parent, folder, pp, meta, settings, apply, load):
        super().__init__(parent)
        self.setWindowTitle('Calibration assistant')
        self.folder, self.apply_fn, self.loader = folder, apply, load
        self.paths = {p.signal.relative_to(folder).as_posix(): p for p in pp}
        self.meta = meta
        self.images, self.zones, self.seed, self.k = {}, [], None, 0
        self.result = None          # last computed proposal; kept in the report until the marks change
        self.base = settings()
        self.q = queue.Queue()
        self.timer = QtCore.QTimer(self, interval=100, timeout=self.poll)
        self.lay = QtWidgets.QVBoxLayout(self)
        self.body = None
        self.setup()

    # ----- common
    def page(self):
        if self.body is not None:
            self.body.setParent(None)
            self.body.deleteLater()
        self.body = QtWidgets.QWidget()
        self.lay.addWidget(self.body)
        return self.body

    def text(self, layout, s, color=None, bold=False):
        lab = QtWidgets.QLabel(s)
        lab.setWordWrap(True)
        lab.setMaximumWidth(720)
        style = (f'color: {color};' if color else '') + ('font-weight: 700; font-size: 12pt;' if bold else '')
        if style:
            lab.setStyleSheet(style)
        layout.addWidget(lab)
        return lab

    def get(self, key):
        if key not in self.images:
            a, m, *_ = self.loader(self.paths[key], self.base)
            self.images[key] = (a, m, cal.display_range(a, m))
        return self.images[key]

    def run(self, work, done, message):
        b = self.page()
        l = QtWidgets.QVBoxLayout(b)
        self.text(l, message)
        self.bar = QtWidgets.QProgressBar()
        self.bar.setMinimumWidth(420)
        l.addWidget(self.bar)
        self.done = done

        def worker():
            try:
                self.q.put(('ok', work(lambda i, n: self.q.put(('step', (i, n))))))
            except Exception as e:
                self.q.put(('error', e))
        threading.Thread(target=worker, daemon=True).start()
        self.timer.start()

    def poll(self):
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == 'step':
                    self.bar.setMaximum(max(val[1], 1))
                    self.bar.setValue(val[0])
                    continue
                self.timer.stop()
                if kind == 'error':
                    QtWidgets.QMessageBox.critical(self, 'Calibration', f'{type(val).__name__}: {val}')
                    self.setup()
                else:
                    self.done(val)
                return
        except queue.Empty:
            pass

    # ----- 1. setup
    def setup(self):
        b = self.page()
        l = QtWidgets.QVBoxLayout(b)
        s = self.base
        self.text(l, 'Calibration assistant', bold=True)
        self.text(l, 'You mark the real granules in small zones taken at random from control and treated images (the condition '
                     'is hidden). The assistant then tests every prominence and minimum raw intensity with the real detection and '
                     'proposes the pair that agrees best with your marks, the same for every condition. Nothing changes until '
                     'you apply it.')
        self.text(l, f'Detection engine: {s.engine} | channel {s.channel} | other settings kept as they are now. '
                     f'Current: prominence {s.prominence}, min. raw intensity {s.count_min}.', GREY)
        groups = {cal.group_of(c) for c, *_ in self.meta.values()}
        if groups != {'Control', 'Treated'}:
            self.text(l, 'This dataset has ' + (' and '.join(sorted(groups)) or 'no') + ' images only: the balance between control '
                         'and treated cannot be checked. Load a dataset with both if you can.', ORANGE)
        row = QtWidgets.QHBoxLayout()
        row.addWidget(QtWidgets.QLabel('Zones to mark (64 × 64 px):'))
        self.n = QtWidgets.QSpinBox()
        self.n.setRange(6, 60)
        self.n.setValue(16)
        row.addWidget(self.n)
        hint = QtWidgets.QLabel('16 zones usually give 150+ granules; mark more if few granules are found.')
        hint.setStyleSheet(f'color: {GREY};')
        row.addWidget(hint)
        row.addStretch()
        l.addLayout(row)
        btns = QtWidgets.QHBoxLayout()
        saved = cal.load_saved(self.folder)
        if saved and all(z.image in self.paths for z in saved[0]):
            zones, seed = saved
            b1 = QtWidgets.QPushButton(f'Continue earlier marks ({sum(z.done for z in zones)}/{len(zones)} zones done)')
            b1.clicked.connect(lambda: self.prepare(zones, seed))
            btns.addWidget(b1)
        b2 = QtWidgets.QPushButton('Draw new zones')
        b2.setObjectName('Accent')
        b2.clicked.connect(self.new_zones)
        btns.addWidget(b2)
        b3 = QtWidgets.QPushButton('Close')
        b3.clicked.connect(self.close)
        btns.addWidget(b3)
        btns.addStretch()
        l.addLayout(btns)

    def new_zones(self):
        n = self.n.value()
        if cal.load_saved(self.folder) and not ask(self, 'Calibration', 'Earlier marks exist for this dataset. Draw new zones? (the '
                                                   'earlier file is replaced when the first new zone is saved)'):
            return

        def work(progress):
            keys = sorted(self.paths)
            src = []
            for i, key in enumerate(keys):
                src.append((key, self.meta.get(key, ('Unknown',))[0], self.get(key)[1]))
                progress(i + 1, len(keys))
            return cal.pick_zones(src, n=n)
        self.run(work, lambda r: self.prepare(*r), 'Reading the images and drawing the zones…')

    def prepare(self, zones, seed):
        def work(progress):
            by = {}
            for z in zones:
                by.setdefault(z.image, []).append(z)
            for i, (key, zs) in enumerate(sorted(by.items())):
                a, m, _ = self.get(key)
                corrected, response = det.signals(a, self.base)
                for z in zs:
                    z.candidates = cal.candidates(a, m, self.base, z, corrected, response)
                progress(i + 1, len(by))
            return zones, seed

        def done(r):
            self.zones, self.seed = r
            self.k = next((j for j, z in enumerate(self.zones) if not z.done), 0)
            self.marking()
        self.run(work, done, 'Finding every candidate maximum in the zones…')

    # ----- 2. marking
    def scale(self):
        return VIEW / (cal.ZONE + 2 * cal.CONTEXT)

    def origin(self, z):
        return z.y - cal.CONTEXT, z.x - cal.CONTEXT

    def marking(self):
        self.result = None
        b = self.page()
        h = QtWidgets.QHBoxLayout(b)
        self.canvas = ZoneCanvas(self)
        h.addWidget(self.canvas)
        side = QtWidgets.QVBoxLayout()
        side.setAlignment(Qt.AlignmentFlag.AlignTop)
        h.addLayout(side)
        self.title = self.text(side, '', bold=True)
        self.info = self.text(side, '')
        self.text(side, 'Grey ring: a maximum the detection can find.\nLeft click on a ring: it is a granule (green).\n'
                        'Left click elsewhere: add a missed granule (cyan).\nRight click: remove a mark.\n'
                        'Judge only the bright square; the dim border is context.\nA zone without granules is valid: just press Next.')
        side.addWidget(QtWidgets.QLabel('Brightness'))
        self.bright = QtWidgets.QSlider(Qt.Orientation.Horizontal)
        self.bright.setRange(4, 30)
        self.bright.setValue(10)
        self.bright.valueChanged.connect(lambda _: self.canvas.update())
        side.addWidget(self.bright)
        self.rings = QtWidgets.QCheckBox('Show rings (H)')
        self.rings.setChecked(True)
        self.rings.toggled.connect(lambda _: self.canvas.update())
        side.addWidget(self.rings)
        nav = QtWidgets.QHBoxLayout()
        for text, f in (('◀ Previous', lambda: self.go(-1)), ('Next ▶', lambda: self.go(1))):
            bt = QtWidgets.QPushButton(text)
            bt.clicked.connect(f)
            nav.addWidget(bt)
        side.addLayout(nav)
        for text, f, accent in (('Clear this zone', self.clear, False), ('Finish and compute', self.compute, True),
                                ('Save and close', self.close, False)):
            bt = QtWidgets.QPushButton(text)
            if accent:
                bt.setObjectName('Accent')
            bt.clicked.connect(f)
            side.addWidget(bt)
        for key, f in ((Qt.Key.Key_Right, lambda: self.go(1)), (Qt.Key.Key_Space, lambda: self.go(1)),
                       (Qt.Key.Key_Left, lambda: self.go(-1)), (Qt.Key.Key_H, lambda: self.rings.toggle())):
            QtGui.QShortcut(QtGui.QKeySequence(key), b, activated=f)
        self.redraw()

    def redraw(self):
        z = self.zones[self.k]
        cand = {tuple(c) for c in z.candidates}
        truth = [tuple(t) for t in z.truth]
        done = sum(x.done for x in self.zones)
        self.title.setText(f'Zone {self.k + 1} / {len(self.zones)}')
        self.info.setText(f'{len(z.truth)} granule(s) marked here ({sum(p in cand for p in truth)} on rings, '
                          f'{sum(p not in cand for p in truth)} added).\n{done} zone(s) done, '
                          f'{sum(len(x.truth) for x in self.zones if x.done)} granules in total.')
        self.canvas.update()

    def clear(self):
        self.zones[self.k].truth = []
        self.redraw()

    def autosave(self):
        if self.result is None:
            cal.save(self.folder, self.zones, self.seed, self.base, None, {'status': 'marking'})

    def go(self, step):
        if step > 0:
            self.zones[self.k].done = True
        try:
            self.autosave()
        except OSError as e:
            QtWidgets.QMessageBox.warning(self, 'Calibration', f'Marks could not be saved next to the dataset: {e}')
        if 0 <= self.k + step < len(self.zones):
            self.k += step
            self.redraw()
        elif step > 0:
            self.redraw()
            if ask(self, 'Calibration', 'All zones are marked. Compute the proposal now?'):
                self.compute()

    def closeEvent(self, e):
        if self.zones:
            try:
                self.autosave()
            except OSError:
                pass
        e.accept()

    # ----- 3. compute and results
    def compute(self):
        self.zones[self.k].done = True
        if sum(z.done for z in self.zones) < 4:
            QtWidgets.QMessageBox.information(self, 'Calibration', 'Mark at least 4 zones first.')
            return
        current = (self.base.prominence, self.base.count_min)

        def work(progress):
            table = cal.evaluate(self.zones, lambda key: self.get(key)[:2], self.base, include=current, progress=progress)
            result = cal.calibrate(self.zones, table, current)
            return result, cal.save(self.folder, self.zones, self.seed, self.base, result, {'status': 'computed'})
        self.run(work, lambda r: self.results(*r), 'Testing every setting with the real detection on the whole images…')

    def table(self, layout, head, rows):
        g = QtWidgets.QGridLayout()
        for j, h in enumerate(head):
            lab = QtWidgets.QLabel(h)
            lab.setStyleSheet(f'color: {GREY};')
            g.addWidget(lab, 0, j)
        for i, row in enumerate(rows, 1):
            for j, v in enumerate(row):
                g.addWidget(QtWidgets.QLabel(str(v)), i, j)
        g.setHorizontalSpacing(18)
        layout.addLayout(g)

    def results(self, res, path):
        self.result = res
        b = self.page()
        l = QtWidgets.QVBoxLayout(b)
        ch, cu, cv = res['chosen'], res['current'], res['cross_validated']
        self.text(l, 'Proposal', bold=True)
        rows = [('Proposal', ch), ('Current', cu)] if cu else [('Proposal', ch)]
        self.table(l, ('', 'Prominence', 'Min. raw intensity', 'F1', 'Precision', 'Recall', 'Detected / marked'),
                   [(n, r['prominence'], r['count_min'], f"{r['f1']:.3f}", f"{r['precision']:.3f}", f"{r['recall']:.3f}",
                     f"{r['count_ratio']:.2f}") for n, r in rows])
        if cv:
            self.text(l, f'Honest estimate (settings chosen without each image, scored on it): F1 {cv["f1"]:.3f}, '
                         f'recall {cv["recall"]:.3f}, precision {cv["precision"]:.3f}.')
        pl = res['plateau']
        ps, is_ = sorted({p for p, _ in pl}), sorted({i for _, i in pl})
        self.text(l, f'{len(pl)} setting(s) score within {cal.NEAR_BEST} F1 of the best: prominence {ps[0]}–{ps[-1]}, '
                     f'min. raw intensity {is_[0]}–{is_[-1]}.', GREY)
        self.text(l, 'Control vs treated (proposal)', bold=True)
        grows = []
        for name, r in sorted(res['groups'].items()):
            s = r['chosen']
            ratio = '–' if s['count_ratio'] != s['count_ratio'] else f"{s['count_ratio']:.2f}"
            grows.append((name, r['zones'], r['granules marked'], f"{s['recall']:.3f}", f"{s['precision']:.3f}", ratio, s['fp']))
        self.table(l, ('Group', 'Zones', 'Granules marked', 'Recall', 'Precision', 'Detected / marked', 'False detections'), grows)
        for w in res['warnings']:
            self.text(l, '⚠ ' + w, ORANGE)
        if not res['warnings']:
            self.text(l, '✓ No warning: agreement is high, stable, and the same for control and treated images.', GREEN)
        self.text(l, f'Report: {path}', GREY)
        btns = QtWidgets.QHBoxLayout()

        def apply():
            if res['warnings'] and not ask(self, 'Calibration', f'{len(res["warnings"])} warning(s) above. Apply these settings anyway?'):
                return
            self.apply_fn(ch['prominence'], ch['count_min'])
            self.close()
        self.apply_button = QtWidgets.QPushButton(f'Apply proposal (prominence {ch["prominence"]}, min. raw intensity {ch["count_min"]})')
        self.apply_button.setObjectName('Accent')
        self.apply_button.clicked.connect(apply)
        btns.addWidget(self.apply_button)
        for text, f in (('Back to marking', self.marking),
                        ('Open report', lambda: os.startfile(str(path)) if hasattr(os, 'startfile') else None),
                        ('Close without applying', self.close)):
            bt = QtWidgets.QPushButton(text)
            bt.clicked.connect(f)
            btns.addWidget(bt)
        btns.addStretch()
        l.addLayout(btns)
