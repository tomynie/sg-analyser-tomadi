"""V10.2: page "Microscope (.lif)": the raw Leica file in, one folder per condition out, then straight to Cells.

    .lif  ->  <lif name>/<Condition> <lif name>/  <image>_MERGED_MAX / _G3BP1_MAX / _ORIGINAL_ZSTACK_<lif name>.tif
The conditions are read from the image names (Ctrl, Gly, Pro...). Spellings that can mean two things (Glu, Asp)
are asked once, in the same Conditions table as page Granules, and remembered.
"""
from pathlib import Path
import queue, threading, traceback
from PySide6 import QtCore, QtWidgets
import sg_conditions
import sg_lif
from sg_cells_qt import card

BLOCKING = ('ambiguous', 'unknown', 'conflict')
STATUS = {'exact': 'recognised', 'typo': 'typo corrected: check', 'csv': 'conditions.csv', 'manual': 'chosen',
          'ambiguous': 'to choose', 'unknown': 'to choose', 'conflict': 'to choose'}


def choose_conditions(parent, rows, chosen=None, always=False):
    """{image name: condition} for every image (Conditions table opened when a name is unclear, or always).
    None if the user cancelled. Spellings ticked "Remember" are kept for the next files."""
    import sg_qt, sg_v4
    chosen = dict(chosen or {})
    detections = {img.name: d for img, d in rows}
    meta = {img.name: (chosen.get(img.name) or d.condition, '') for img, d in rows}
    for name, c in chosen.items():
        if name in detections:
            detections[name] = sg_conditions.Detection(c, 'manual', detections[name].source)
    need = [n for n, d in detections.items() if d.status in BLOCKING]
    if need or always:
        dlg = sg_qt.ConditionsDialog(parent, detections, meta, sg_v4.condition_aliases())
        if dlg.exec() != QtWidgets.QDialog.DialogCode.Accepted:
            return None
        for spelling, name in dlg.remember:
            aliases = sg_qt.load_cfg().get('condition_aliases', {})
            aliases = aliases if isinstance(aliases, dict) else {}
            aliases[sg_conditions.norm(spelling)] = name
            sg_qt.save_cfg(condition_aliases=aliases)
        for k, v in dlg.changes.items():
            detections[k] = sg_conditions.Detection(v, 'manual', detections[k].source)
            meta[k] = (v, '')
    left = [n for n, d in detections.items() if d.status in BLOCKING and n not in chosen]
    if left:
        QtWidgets.QMessageBox.warning(parent, 'Conditions', 'Choose the condition of: ' + ', '.join(left[:8]) +
                                      (' …' if len(left) > 8 else ''))
        return None
    return {n: meta[n][0] for n in detections if detections[n].status == 'manual' or n in chosen}


class LifPage(QtWidgets.QWidget):
    """Mode "① Microscope": split a .lif into one folder per condition, then propose the cell segmentation."""
    def __init__(self, win):
        super().__init__()
        self.win = win
        self.q = queue.Queue()
        self.busy = False
        self.lif, self.rows, self.skipped, self.chosen = None, [], [], {}
        self.setAcceptDrops(True)
        main = QtWidgets.QHBoxLayout(self)
        main.setContentsMargins(0, 0, 0, 0)
        col = QtWidgets.QVBoxLayout()

        a, al = card('1 · MICROSCOPE FILE  (.lif from Leica LAS X, as it is)')
        row = QtWidgets.QHBoxLayout()
        self.file = QtWidgets.QLineEdit()
        self.file.setReadOnly(True)
        self.file.setPlaceholderText('Drop the .lif file here, or Choose…')
        row.addWidget(self.file, 1)
        b = QtWidgets.QPushButton('Choose .lif…')
        b.setObjectName('Accent')
        b.clicked.connect(self.pick)
        row.addWidget(b)
        al.addLayout(row)
        self.info = QtWidgets.QLabel('The date and the technique are taken from the file name (e.g. "12.9.2026 As"): '
                                     'every folder and every image carries them.')
        self.info.setObjectName('Subtle')
        self.info.setWordWrap(True)
        al.addWidget(self.info)
        col.addWidget(a)

        c, cl = card('3 · G3BP1 CHANNEL  AND  WHERE')
        form = QtWidgets.QFormLayout()
        self.channel = QtWidgets.QComboBox()
        form.addRow('G3BP1 channel', self.channel)
        out = QtWidgets.QHBoxLayout()
        self.out = QtWidgets.QLineEdit()
        self.out.setPlaceholderText('Next to the .lif file')
        out.addWidget(self.out, 1)
        b = QtWidgets.QPushButton('Browse…')
        b.clicked.connect(self.pick_out)
        out.addWidget(b)
        form.addRow('Folder', out)
        cl.addLayout(form)
        self.preview = QtWidgets.QLabel('')
        self.preview.setObjectName('Subtle')
        self.preview.setWordWrap(True)
        self.preview.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
        cl.addWidget(self.preview)
        col.addWidget(c)

        d, dl = card('4 · SPLIT')
        self.go = QtWidgets.QPushButton('Split into one folder per condition')
        self.go.setObjectName('Accent')
        self.go.setEnabled(False)
        self.go.clicked.connect(self.start)
        dl.addWidget(self.go)
        self.progress = QtWidgets.QProgressBar()
        self.progress.setVisible(False)
        dl.addWidget(self.progress)
        self.status = QtWidgets.QLabel('Nothing is changed in the .lif file. Existing folders are never overwritten.')
        self.status.setObjectName('Subtle')
        self.status.setWordWrap(True)
        dl.addWidget(self.status)
        col.addWidget(d)
        col.addStretch(1)
        main.addLayout(col, 1)

        e, el = card('2 · IMAGES FOUND  (one row per field of view)')
        self.table = QtWidgets.QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(['Image', 'Condition', 'Status', 'Z planes', 'Channels'])
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.horizontalHeader().setStretchLastSection(True)
        el.addWidget(self.table, 1)
        r = QtWidgets.QHBoxLayout()
        self.summary = QtWidgets.QLabel('')
        self.summary.setWordWrap(True)
        r.addWidget(self.summary, 1)
        self.cond_btn = QtWidgets.QPushButton('Conditions…')
        self.cond_btn.setEnabled(False)
        self.cond_btn.clicked.connect(lambda: self.conditions(always=True))
        r.addWidget(self.cond_btn)
        el.addLayout(r)
        main.addWidget(e, 1)
        self.timer = QtCore.QTimer(self, interval=100, timeout=self.poll)

    # ----- file
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() and any(u.toLocalFile().casefold().endswith('.lif') for u in e.mimeData().urls()):
            e.acceptProposedAction()

    def dropEvent(self, e):
        for u in e.mimeData().urls():
            if u.toLocalFile().casefold().endswith('.lif'):
                self.load(u.toLocalFile())
                return

    def pick(self):
        f, _ = QtWidgets.QFileDialog.getOpenFileName(self, 'Leica file', str(self.lif.parent) if self.lif else '',
                                                     'Leica LIF (*.lif)')
        if f:
            self.load(f)

    def pick_out(self):
        f = QtWidgets.QFileDialog.getExistingDirectory(self, 'Where to create the folders')
        if f:
            self.out.setText(f)
            self.update_preview()

    def load(self, path):
        if self.busy:
            return False
        path = Path(path)
        import sg_v4
        try:
            rows, skipped = sg_lif.plan(path, sg_v4.condition_aliases())
        except Exception as e:
            QtWidgets.QMessageBox.critical(self, 'Leica file', f'Cannot read {path.name}:\n{e}')
            return False
        self.lif, self.rows, self.skipped, self.chosen = path, rows, skipped, {}
        self.file.setText(str(path))
        self.info.setText(f'{path.name}  ·  {path.stat().st_size / 1e6:.0f} MB  ·  label of every file: '
                          f'"{sg_lif.label(path.stem)}"')
        self.channel.clear()
        if rows:
            img = rows[0][0]
            auto = sg_lif.g3bp1_channel(img)
            for i, ch in enumerate(img.channels):
                text = f'Channel {i + 1}  ·  {ch.lut or "?"}' + (f'  ·  {ch.dye.split("/")[-1]}' if ch.dye else '')
                self.channel.addItem(text + ('   (found automatically)' if i == auto else ''), i)
            if auto is not None:
                self.channel.setCurrentIndex(auto)
        self.fill()
        return True

    def fill(self):
        self.table.setRowCount(0)
        need = 0
        for img, d in self.rows:
            r = self.table.rowCount()
            self.table.insertRow(r)
            cond = self.chosen.get(img.name) or d.condition
            status = 'chosen' if img.name in self.chosen else STATUS.get(d.status, d.status)
            need += status == 'to choose'
            z, _, _ = img.dims.get('z', (1, 0, 0))
            for j, v in enumerate((img.name, cond, status, str(z), str(len(img.channels)))):
                it = QtWidgets.QTableWidgetItem(v)
                if j == 2 and status == 'to choose':
                    it.setForeground(QtCore.Qt.GlobalColor.darkYellow)
                self.table.setItem(r, j, it)
        for img in self.skipped:
            r = self.table.rowCount()
            self.table.insertRow(r)
            for j, v in enumerate((img.name, '', 'not split: ' + img.problem, '', '')):
                self.table.setItem(r, j, QtWidgets.QTableWidgetItem(v))
        self.table.resizeColumnsToContents()
        conds = {self.chosen.get(i.name) or d.condition for i, d in self.rows}
        self.summary.setText(f'{len(self.rows)} image(s) · {len(conds)} condition(s)' +
                             (f' · {need} to choose (Conditions…)' if need else '') +
                             (f' · {len(self.skipped)} not split' if self.skipped else ''))
        self.cond_btn.setEnabled(bool(self.rows))
        self.go.setEnabled(bool(self.rows) and not self.busy)
        self.update_preview()

    def update_preview(self):
        if not self.lif:
            self.preview.setText('')
            return
        tag = sg_lif.label(self.lif.stem)
        base = Path(self.out.text()) if self.out.text().strip() else self.lif.parent
        first = self.rows[0][0].name if self.rows else 'Ctrl 1.1'
        cond = (self.chosen.get(first) or self.rows[0][1].condition) if self.rows else 'Control'
        self.preview.setText(f'Creates  {base / tag}\n   └ {cond} {tag}\\\n'
                             f'        {first}_MERGED_MAX_{tag}.tif   (maximum, every channel)\n'
                             f'        {first}_G3BP1_MAX_{tag}.tif    (maximum, G3BP1 only)\n'
                             f'        {first}_ORIGINAL_ZSTACK_{tag}.tif   (every plane, untouched)')

    def conditions(self, always=False):
        got = choose_conditions(self, self.rows, self.chosen, always=always)
        if got is None:
            return False
        self.chosen.update(got)
        self.fill()
        return True

    # ----- split
    def start(self, then=None):
        """then(root, folders, summary, error): called at the end instead of the questions (used by tests)."""
        if self.busy or not self.rows:
            return False
        if any(d.status in BLOCKING and img.name not in self.chosen for img, d in self.rows) and not self.conditions():
            return False
        self.busy, self.then = True, then
        self.go.setEnabled(False)
        self.progress.setVisible(True)
        self.progress.setRange(0, len(self.rows))
        lif, out, chosen = self.lif, (self.out.text().strip() or None), dict(self.chosen)
        channel = self.channel.currentData()
        import sg_v4
        custom = sg_v4.condition_aliases()

        def worker():
            try:
                res = sg_lif.split(lif, out, chosen, channel, progress=lambda i, n, name: self.q.put(('progress', (i, name))),
                                   custom=custom)
                self.q.put(('done', res))
            except Exception:
                self.q.put(('error', traceback.format_exc()))
        threading.Thread(target=worker, daemon=True).start()
        self.timer.start()
        return True

    def poll(self):
        try:
            while True:
                kind, val = self.q.get_nowait()
                if kind == 'progress':
                    self.progress.setValue(val[0])
                    self.status.setText(f'Writing {val[1]}…')
                    continue
                self.timer.stop()
                self.busy = False
                self.progress.setVisible(False)
                self.go.setEnabled(bool(self.rows))
                then, self.then = self.then, None
                if kind == 'error':
                    self.status.setText('The split failed: nothing usable was written.')
                    if then:
                        then(None, None, None, val)
                    else:
                        QtWidgets.QMessageBox.critical(self, 'Leica file', val.strip().splitlines()[-1])
                    return
                root, folders, summary = val
                self.result = val
                text = (f'Done: {len(summary["images"])} image(s) in {len(folders)} folder(s), in\n{root}\n\n' +
                        '\n'.join(f'  {c}: {sum(1 for x in summary["images"] if x["condition"] == c)} image(s)' for c in folders))
                self.status.setText(text.split('\n\n')[0])
                if then:
                    then(root, folders, summary, None)
                    return
                if QtWidgets.QMessageBox.question(
                        self, 'Next step', text + '\n\nSegment the cells now (page ② Cells, these folders)?'
                ) == QtWidgets.QMessageBox.StandardButton.Yes:
                    self.to_cells(folders)
                return
        except queue.Empty:
            pass

    def to_cells(self, folders):
        page = self.win.cells_page
        page.sources.clear()
        page.sources.add(list(folders.values()))
        page.model.prefer_hadi()
        self.win.set_mode(0)
