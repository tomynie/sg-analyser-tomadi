"""V10.2 PySide6 pages: ① Cells (segmentation + Cellpose-like correction), ③ Full automatic (one intervention).
A stand-in model replaces Cellpose; the counting is the engine's (compared with a direct sg_v4.batch call)."""
import json
import os
import shutil
import time

import numpy as np
import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
pytest.importorskip('PySide6')

import sg_cellpose as cp
import sg_corrections
import sg_maskedit
import sg_safeload
import sg_v4
from conftest import ROOT

EXAMPLE = ROOT / 'EXAMPLE'


class Model:
    """Stand-in Cellpose: gives back the lab mask of the image (so the counting can be compared)."""
    def eval(self, image, **k):
        return Model.masks.pop(0), None


def two_conditions(tmp_path, drop=()):
    """Alanine and Control folders (copies of EXAMPLE), with the masks of `drop` removed (images to segment)."""
    data = tmp_path / 'data'
    for cond, prefix in (('Alanine', 'ALA'), ('Control', 'CTRL')):
        d = data / cond
        d.mkdir(parents=True)
        for f in (EXAMPLE / 'Alanine').iterdir():
            shutil.copy2(f, d / f.name.replace('ALA', prefix))
    lab = []
    for rel in drop:
        npy = data / rel
        lab.append(sg_safeload.load_cellpose_masks(npy))
        npy.unlink()
    Model.masks = lab
    return data


@pytest.fixture
def win(tmp_path, monkeypatch):
    import sg_qt
    from PySide6 import QtWidgets
    monkeypatch.setattr(sg_qt.Path, 'home', lambda: tmp_path)
    said = []
    monkeypatch.setattr(sg_qt, 'ask', lambda parent, title, text: said.append(title) or True)
    answers = {'Start': True, 'Next step': False, 'Full automatic: finished': False}
    monkeypatch.setattr(QtWidgets.QMessageBox, 'question',
                        lambda parent, title, text, *a, **k: said.append(title) or (
                            QtWidgets.QMessageBox.StandardButton.Yes if answers.get(title, True) else QtWidgets.QMessageBox.StandardButton.No))
    for kind in ('information', 'warning', 'critical'):
        monkeypatch.setattr(QtWidgets.QMessageBox, kind, lambda *a, kind=kind, **k: said.append(kind + ': ' + str(a[1]) + ' ' + str(a[2])[:400]))
    monkeypatch.setattr(cp, 'available', lambda: (True, 'stand-in'))
    real = cp.Segmenter
    monkeypatch.setattr(cp, 'Segmenter', lambda cfg, model=None: real(cfg, model=Model()))
    app = sg_qt.app()
    w = sg_qt.MainWindow(ask_trusted=False)
    w.said = said
    w.engine.setCurrentText('Local multiscale')
    w.v['prominence'].setValue(3)
    yield w, app
    w.edits = sg_corrections.Store()
    w.close()


def pump(app, cond, limit=300):
    end = time.time() + limit
    while not cond():
        assert time.time() < end
        app.processEvents()
        time.sleep(.02)


def test_cells_page_segments_into_each_folder_then_opens_granules(win, tmp_path):
    w, app = win
    data = two_conditions(tmp_path, drop=['Alanine/ALA_1.1_001_seg.npy', 'Control/CTRL_1.2_004_seg.npy'])
    page = w.cells_page
    w.set_mode(0)
    page.sources.add([data / 'Alanine', data / 'Control'])
    assert len(page.todo) == 2 and len(page.pairs) == 6
    assert page.start()
    pump(app, lambda: not page.busy)
    assert (data / 'Alanine' / 'ALA_1.1_001_cp_masks.tif').is_file()            # each mask in its own folder
    assert (data / 'Control' / 'CTRL_1.2_004_cp_masks.tif').is_file()
    assert len(page.pairs) == 8 and not page.todo
    assert 'Next step' in w.said
    page.to_granules()
    assert w.stack.currentIndex() == 1 and len(w.pp) == 8


def test_editor_follows_the_cellpose_gui_controls(win, tmp_path):
    from PySide6 import QtCore
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    w, app = win
    data = two_conditions(tmp_path, drop=['Alanine/ALA_1.1_001_seg.npy'])
    page = w.cells_page
    page.sources.add([data / 'Alanine'])
    page.start()
    pump(app, lambda: not page.busy)
    w.set_mode(0)
    w.resize(1400, 900)
    w.show()
    page.images.setCurrentRow(0)
    c = page.canvas
    app.processEvents()
    c.fit()
    mask = data / 'Alanine' / 'ALA_1.1_001_cp_masks.tif'
    assert c.mask_path == mask
    n0 = c.cells()
    free = np.argwhere(c.mask.m == 0)
    # an empty square of background to draw in
    y0, x0 = next((y, x) for y, x in free[::97] if y + 12 < c.mask.m.shape[0] and x + 12 < c.mask.m.shape[1]
                  and not c.mask.m[y:y + 12, x:x + 12].any())
    at = lambda x, y: QtCore.QPoint(int(c.off.x() + (x + .5) * c.scale), int(c.off.y() + (y + .5) * c.scale))
    QTest.mouseClick(c, Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier, at(x0, y0))       # start
    for x, y in [(x0 + 10, y0), (x0 + 10, y0 + 10), (x0, y0 + 10)]:
        QTest.mouseMove(c, at(x, y))
    QTest.mouseClick(c, Qt.MouseButton.RightButton, Qt.KeyboardModifier.NoModifier, at(x0, y0 + 10))  # close
    assert c.cells() == n0 + 1
    assert sg_maskedit.load(mask).max() == n0 + 1                                  # saved at once, like Cellpose
    hist = list((mask.parent / sg_maskedit.HISTORY).iterdir())
    assert len(hist) == 1                                                          # previous version kept once
    new = int(c.mask.m[y0 + 5, x0 + 5])
    QTest.mouseClick(c, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier, at(x0 + 5, y0 + 5))  # delete
    assert c.cells() == n0 and not (c.mask.m == new).any()
    QTest.keyClick(c, Qt.Key.Key_Y, Qt.KeyboardModifier.ControlModifier)          # restore deleted
    assert c.cells() == n0 + 1
    QTest.keyClick(c, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)          # undo
    assert c.cells() == n0
    QTest.keyClick(c, Qt.Key.Key_X)
    QTest.keyClick(c, Qt.Key.Key_Z)
    assert not c.show_masks and not c.show_outlines
    QTest.keyClick(c, Qt.Key.Key_W)
    assert c.colour == 'Blue'
    QTest.keyClick(c, Qt.Key.Key_G)
    assert c.colour == 'Green'
    QTest.keyClick(c, Qt.Key.Key_Period)
    assert c.brush_i == 1
    QTest.keyClick(c, Qt.Key.Key_D)
    assert page.images.currentRow() == 1
    assert len(list((mask.parent / sg_maskedit.HISTORY).iterdir())) == 1          # still one copy for that image
    doc = json.loads((data / 'Alanine' / cp.LOG).read_text(encoding='utf-8'))
    assert len(doc['corrections']) >= 4 and doc['corrections'][-1]['cells'] == n0
    assert sg_v4.scan(data / 'Alanine')[0][0].mask == mask                         # history never read as images


def test_full_automatic_one_intervention_gives_the_engine_results(win, tmp_path):
    w, app = win
    data = two_conditions(tmp_path, drop=['Alanine/ALA_1.1_001_seg.npy'])
    out = tmp_path / 'out'
    out.mkdir()
    page = w.auto_page
    w.set_mode(2)
    page.sources.add([data / 'Alanine', data / 'Control'])
    page.out.setText(str(out))
    page.start()
    pump(app, lambda: not page.busy and not w.busy)
    asked = [t for t in w.said if not t.startswith(('information', 'warning', 'critical'))]
    assert asked == ['Start', 'Full automatic: finished'], w.said                 # one question before, one report after
    assert (data / 'Alanine' / 'ALA_1.1_001_cp_masks.tif').is_file()
    run = next(out.glob('SG_V10_*'))
    books = sorted(p.name.split('_')[0] for p in run.glob('*.xlsx') if not p.name.startswith('Global'))
    assert books == ['Alanine', 'Control']                                       # one workbook per condition
    assert any(p.name.startswith('Global_Comparison') for p in run.glob('*.xlsx'))
    pp, log = sg_v4.scan(data)
    meta = sg_v4.get_meta(data, pp)
    sg_v4.batch(data, pp, tmp_path / 'ref', w.settings(), meta, log, runid='R')
    load = lambda d: json.loads(next((d / 'Technical_data').glob('Experiment_data_*.json')).read_text(encoding='utf-8'))
    assert load(run)['cells'] == load(tmp_path / 'ref')['cells']


def test_full_automatic_asks_unknown_conditions_before_starting(win, tmp_path, monkeypatch):
    import sg_qt
    w, app = win
    data = two_conditions(tmp_path)
    (data / 'Control').rename(data / 'Xyz12')
    for p in (data / 'Xyz12').iterdir():                   # neither folder nor file name says the condition
        p.rename(p.with_name(p.name.replace('CTRL', 'XYZ')))
    shown = []

    class Dialog:
        def __init__(self, parent, dets, meta, custom):
            shown.append(sorted({d.status for d in dets.values()}))
            self.changes = {k: 'Control' for k, d in dets.items() if d.status not in ('exact', 'csv', 'manual')}
            self.remember = []

        def exec(self):
            return 1
    monkeypatch.setattr(sg_qt, 'ConditionsDialog', Dialog)
    out = tmp_path / 'out'
    out.mkdir()
    page = w.auto_page
    page.sources.add([data / 'Alanine', data / 'Xyz12'])
    page.out.setText(str(out))
    page.start()
    pump(app, lambda: not page.busy and not w.busy)
    assert shown and not any(t.startswith('warning') for t in w.said), w.said
    run = next(out.glob('SG_V10_*'))
    assert sorted(p.name.split('_')[0] for p in run.glob('*.xlsx') if not p.name.startswith('Global')) == ['Alanine', 'Control']


def test_editor_v10_3_tools_with_the_mouse(win, tmp_path):
    """Toolbar tools: brush adds, eraser removes, cut splits, clean-up; image source and display options;
    the image can be moved while an outline is being drawn; hiding the masks hides their outlines."""
    from PySide6 import QtCore
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    w, app = win
    data = two_conditions(tmp_path)
    page = w.cells_page
    page.sources.add([data / 'Alanine'])
    w.set_mode(0)
    w.resize(1400, 900)
    w.show()
    page.images.setCurrentRow(0)
    c = page.canvas
    app.processEvents()
    c.fit()
    at = lambda x, y: QtCore.QPoint(int(c.off.x() + (x + .5) * c.scale), int(c.off.y() + (y + .5) * c.scale))
    lab = int(np.bincount(c.mask.m.ravel())[1:].argmax()) + 1                      # biggest cell
    ys, xs = np.nonzero(c.mask.m == lab)
    cy, cx = int(np.median(ys)), int(np.median(xs))
    n0 = c.cells()
    # cut: a vertical line through the whole cell
    page.tool_buttons['Cut'].click()
    assert c.tool == 'Cut'
    QTest.mousePress(c, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at(cx, ys.min() - 3))
    QTest.mouseMove(c, at(cx, ys.max() + 3))
    QTest.mouseRelease(c, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at(cx, ys.max() + 3))
    assert c.cells() >= n0 + 1
    QTest.keyClick(c, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert c.cells() == n0
    # eraser then brush on the same spot
    QTest.keyClick(c, Qt.Key.Key_4)
    assert c.tool == 'Eraser' and page.tool_buttons['Eraser'].isChecked()
    QTest.mousePress(c, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at(cx, cy))
    QTest.mouseMove(c, at(cx + 2, cy))
    QTest.mouseRelease(c, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at(cx + 2, cy))
    assert c.mask.m[cy, cx] == 0
    page.tool_buttons['Brush'].click()
    QTest.mousePress(c, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at(cx + c.radius + 3, cy))
    QTest.mouseMove(c, at(cx, cy))
    QTest.mouseRelease(c, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at(cx, cy))
    assert c.mask.m[cy, cx] == lab                                                  # painted back into the same cell
    assert sg_maskedit.load(c.mask_path)[cy, cx] == lab                             # saved at once
    # clean-up button
    c.mask.m[cy - 1:cy + 2, cx - 1:cx + 2] = 0
    page.clean_btn.click()
    assert c.mask.m[cy, cx] == lab
    # outline: the image can be moved while drawing, the outline continues
    page.tool_buttons['Outline'].click()
    QTest.mouseClick(c, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, at(5, 5))
    assert c.stroke is not None
    off = QtCore.QPointF(c.off)
    QTest.mousePress(c, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QtCore.QPoint(300, 300))
    QTest.mouseMove(c, QtCore.QPoint(340, 330))
    QTest.mouseRelease(c, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QtCore.QPoint(340, 330))
    assert c.stroke is not None and c.off != off                                   # moved, still drawing
    QTest.keyClick(c, Qt.Key.Key_Escape)
    assert c.stroke is None
    # display: masks off hides the outlines too; brightness and source
    before = c.composite.copy()
    page.masks_box.setChecked(False)
    page.bright.setValue(100)
    plain = c.composite.copy()
    from sg_cells_qt import display
    import sg_cellpose
    raw = display(sg_cellpose.read_image(c.image_path))
    got = np.frombuffer(plain.constBits(), np.uint8).reshape(plain.height(), plain.bytesPerLine())[:, :raw.shape[1] * 3]
    assert (got.reshape(raw.shape) == raw).all() and plain != before             # image alone, no outline left
    page.bright.setValue(200)
    assert c.bright == 2.0
    page.source.setCurrentText('G3BP1 only')
    assert c.image_path == page.pairs[0].signal
