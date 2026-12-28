"""V10 PySide6 interface (sg_qt): it only collects choices, every number must be the one sg_v4 gives.
Runs without a screen (Qt 'offscreen'); message boxes are answered by the test."""
import json
import os
import shutil
import time

import pytest

os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
if os.path.isdir('C:/Windows/Fonts'):
    os.environ.setdefault('QT_QPA_FONTDIR', 'C:/Windows/Fonts')     # real fonts: widths as on screen
pytest.importorskip('PySide6')

import sg_corrections
import sg_v4
from conftest import ROOT

EXAMPLE = ROOT / 'EXAMPLE'


@pytest.fixture
def win(tmp_path, monkeypatch):
    import sg_qt
    from PySide6 import QtWidgets
    monkeypatch.setattr(sg_qt.Path, 'home', lambda: tmp_path)          # own user config, no Fiji folder
    said = []
    monkeypatch.setattr(sg_qt, 'ask', lambda parent, title, text: said.append(title) or True)
    monkeypatch.setattr(sg_qt.os, 'startfile', lambda *a, **k: said.append('startfile'), raising=False)   # never open Excel on screen
    for kind in ('information', 'warning', 'critical'):
        monkeypatch.setattr(QtWidgets.QMessageBox, kind, lambda *a, kind=kind, **k: said.append(kind + ': ' + str(a[1])))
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


def copy_example(tmp_path):
    data = tmp_path / 'data'
    shutil.copytree(EXAMPLE, data)
    return data


def test_settings_and_preview_are_the_engine_ones(win):
    w, app = win
    w.open_folder(str(EXAMPLE))
    s = w.settings()
    assert s == sg_v4.Settings(prominence=3, engine='Local multiscale', fiji_dir='')
    p = w.pp[0]
    a, m, sx, sy = sg_v4.load(p, s)
    ref = sg_v4.compute(a, m, sx, sy, s, w.current)
    assert w.d['results'][0][-1] == ref['results'][0][-1]
    assert [g[:4] for g in w.d['results'][0][1]] == [g[:4] for g in ref['results'][0][1]]
    assert '→ ' + str(ref['results'][0][-1]['count']) + ' counted' in w.info.text()


def test_corrections_and_batch_give_the_engine_results(win, tmp_path):
    w, app = win
    data = copy_example(tmp_path)
    w.open_folder(str(data))
    w.v['count_min'].setValue(20)
    pump(app, lambda: w.d is not None and w.preview_signature == sg_v4.signature(w.settings()))
    before = w.d['results'][0][-1]['count']
    w.editmode.setCurrentText('Remove granule')
    y, x = w.d['results'][0][1][0][3], w.d['results'][0][1][0][2]
    H, W = w.d['m'].shape
    w.view_click((x + .5) / W, (y + .5) / H)
    assert w.d['results'][0][-1]['count'] == before - 1
    w.undo()
    assert w.d['results'][0][-1]['count'] == before
    w.view_click((x + .5) / W, (y + .5) / H)
    edits = w.edits.copy()
    out = tmp_path / 'out'
    out.mkdir()
    w.start_batch(output_folder=str(out))
    pump(app, lambda: not w.busy)
    run = next(out.glob('SG_V10_*'))
    assert 'Confirm' in w.said and not any(t.startswith('critical') for t in w.said), w.said
    s = w.settings()
    meta = sg_v4.get_meta(data, w.pp)
    pp, log = sg_v4.scan(data)
    sg_v4.batch(data, pp, tmp_path / 'ref', s, meta, log, edits=edits, runid='R')
    load = lambda d: json.loads(next((d / 'Technical_data').glob('Experiment_data_*.json')).read_text(encoding='utf-8'))
    assert load(run)['cells'] == load(tmp_path / 'ref')['cells']


def test_unrecognised_condition_blocks_the_run(win, tmp_path, monkeypatch):
    w, app = win
    data = tmp_path / 'data'
    (data / 'Xyz12').mkdir(parents=True)
    for f in (EXAMPLE / 'Alanine').iterdir():
        if f.name.startswith('ALA_1.1_001'):
            shutil.copy(f, data / 'Xyz12' / f.name.replace('ALA', 'XYZ'))
    w.open_folder(str(data))
    assert w.cond_btn.text().startswith('⚠') and w.glow_timer.isActive()
    opened = []
    monkeypatch.setattr(w, 'conditions_dialog', lambda: opened.append(1))
    out = tmp_path / 'out'
    out.mkdir()
    w.start_batch(output_folder=str(out))
    assert opened == [1] and not list(out.iterdir()) and not w.busy
    w.cond.setText('Glycine')                      # a condition typed for this image unblocks it, as in the Tk interface
    w.store_current()
    assert not w.cond_btn.text().startswith('⚠') and not w.glow_timer.isActive()


def test_display_and_audit_windows(win, tmp_path, monkeypatch):
    import sg_audit
    import sg_qt
    w, app = win
    w.open_folder(str(EXAMPLE))
    dlg = sg_qt.DisplayDialog(w, w.display_prefs)
    dlg.lv.setChecked(False)
    dlg.vv['Threshold'].setChecked(False)
    dlg.done_with(None)
    assert not dlg.result_['legend'] and 'Threshold' not in dlg.result_['views']
    snap = w.d
    path = sg_audit.export(tmp_path, snap, w.settings(), 'R1')
    assert (path / 'R1_exact_signal.tif').is_file() and (path / 'R1_Maxima_audit.xlsx').is_file()
    pts = snap['raw_peaks'].tolist()
    table = tmp_path / 'fiji.csv'
    table.write_text(' ,X,Y\n' + ''.join(f'{i},{x},{y}\n' for i, (y, x) in enumerate(pts)), encoding='utf-8')
    text, only_fiji, only_app = sg_audit.compare(table, snap)
    assert 'Exact raw coordinate match.' in text and not only_fiji and not only_app
    table.write_text(' ,X,Y\n' + ''.join(f'{i},{x},{y}\n' for i, (y, x) in enumerate(pts[1:])), encoding='utf-8')
    text, only_fiji, only_app = sg_audit.compare(table, snap)
    assert only_app == {tuple(pts[0])} and not only_fiji
    a = sg_qt.AuditDialog(w, snap, w.settings())
    assert sg_audit.NOTE in a.text.toPlainText()


def test_merge_gives_the_engine_merge(win, tmp_path, monkeypatch):
    import sg_experiments as exp
    import sg_qt
    from PySide6 import QtWidgets
    w, app = win
    data = copy_example(tmp_path)                       # distinct well / photo per image, as merging requires
    for f in (data / 'Alanine').iterdir():
        f.rename(f.with_name(f.name.replace('1.1_002', '2.1_002').replace('1.2_004', '2.2_004')))
    pp, log = sg_v4.scan(data)
    s = sg_v4.Settings(prominence=3, engine='Local multiscale')
    sg_v4.batch(data, pp, tmp_path / 'run', s, sg_v4.get_meta(data, pp, custom={}), log, runid='R1',
                experiment=dict(exp.DEFAULT, id='EXP1'))
    archive = str(next((tmp_path / 'run' / 'Technical_data').glob('Experiment_data_*.json')))
    (tmp_path / 'qt').mkdir()
    (tmp_path / 'ref').mkdir()
    monkeypatch.setattr(QtWidgets.QFileDialog, 'getOpenFileNames', lambda *a, **k: ([archive], ''))
    monkeypatch.setattr(QtWidgets.QFileDialog, 'getExistingDirectory', lambda *a, **k: str(tmp_path / 'qt'))
    monkeypatch.setattr(sg_qt, 'ask', lambda *a: False)                       # no more archives
    monkeypatch.setattr(QtWidgets.QMessageBox, 'exec', lambda self: QtWidgets.QMessageBox.StandardButton.No)
    monkeypatch.setattr(sg_qt.os, 'startfile', lambda p: None, raising=False)
    w.merge_previous()
    pump(app, lambda: not w.busy)
    ref = exp.merge([archive], str(tmp_path / 'ref'), dict(w.experiment), False)
    got = w.last_output
    assert got is not None and got.parent == tmp_path / 'qt'
    import baseline_exports as be
    files = lambda p: sorted(be.norm(f.relative_to(p).as_posix()) for f in p.rglob('*') if f.is_file())
    book = lambda p: {sh: {r: {k: be.norm(v) for k, v in e.items()} for r, e in cells.items()}
                      for sh, cells in be.read_xlsx(next(p.glob('Global_Comparison_*.xlsx'))).items()}
    assert files(got) == files(ref) and book(got) == book(ref)          # same files, every cell identical


def test_calibration_window_marks_computes_and_applies(win, tmp_path, monkeypatch):
    import sg_calibration as c
    import sg_calibration_qt as cq
    from PySide6 import QtCore
    w, app = win
    data = copy_example(tmp_path)
    w.open_folder(str(data))
    asked = []
    monkeypatch.setattr(cq, 'ask', lambda *a: asked.append(a[1]) or True)
    w.calibration_assistant()
    a = w.calibration
    a.n.setValue(8)
    a.new_zones()
    pump(app, lambda: a.zones and hasattr(a, 'canvas'))
    f = a.scale()
    for _ in range(len(a.zones)):
        z = a.zones[a.k]
        oy, ox = a.origin(z)
        for y, x in z.candidates[:4]:
            assert c.mark(z, y, x)                                   # same rule as a click on the ring
        assert len(z.truth) == min(4, len(z.candidates))
        a.go(1)
    assert c.load_saved(data)[0][0].done
    pump(app, lambda: hasattr(a, 'apply_button'))
    before = (w.v['prominence'].value(), w.v['count_min'].value())
    a.apply_button.click()
    rep = json.loads((data / c.FILE).read_text(encoding='utf-8'))['result']
    assert (w.v['prominence'].value(), w.v['count_min'].value()) == (rep['chosen']['prominence'], rep['chosen']['count_min'])
    assert ('Calibration' in asked) and before == (3, 0)


def test_images_without_mask_are_segmented_then_opened(win, tmp_path, monkeypatch):
    import sg_cellpose
    import sg_qt
    import sg_safeload
    from PySide6 import QtWidgets
    w, app = win
    data = copy_example(tmp_path)
    npy = data / 'Alanine' / 'ALA_1.1_001_seg.npy'
    original = sg_safeload.load_cellpose_masks(npy)
    npy.unlink()

    class Stand_in:
        def eval(self, image, **k):
            return original.copy(), None
    monkeypatch.setattr(sg_cellpose, 'available', lambda: (True, 'stand-in'))
    real = sg_cellpose.Segmenter
    monkeypatch.setattr(sg_cellpose, 'Segmenter', lambda cfg, model=None: real(cfg, model=Stand_in()))
    shown = []

    def accept(dlg):
        shown.append(dlg.fields['flow'].text())
        dlg.start()
        return QtWidgets.QDialog.DialogCode.Accepted
    monkeypatch.setattr(sg_qt.CellposeDialog, 'exec', accept)
    w.open_folder(str(data))
    pump(app, lambda: not w.busy and len(w.pp) == 4)
    assert shown == ['0.4'] and (data / 'Alanine' / 'ALA_1.1_001_cp_masks.tif').is_file()
    assert any('Cellpose' in t for t in w.said)


def test_desktop_launcher_starts_qt_else_classic(monkeypatch):
    import runpy, sys, types
    started = []
    monkeypatch.setitem(sys.modules, 'sg_qt', types.SimpleNamespace(main=lambda *a: started.append('qt') or 0))
    monkeypatch.setitem(sys.modules, 'sg_v4', types.SimpleNamespace(gui=lambda: started.append('tk')))
    cwd = os.getcwd()
    try:
        with pytest.raises(SystemExit):
            runpy.run_path(str(ROOT / 'Tomadi.pyw'))
        monkeypatch.setitem(sys.modules, 'PySide6', None)          # PySide6 missing -> classic interface
        runpy.run_path(str(ROOT / 'Tomadi.pyw'))
    finally:
        os.chdir(cwd)
    assert started == ['qt', 'tk']


def test_mouse_wheel_never_changes_a_setting(win):
    """Scrolling over a value field, a list or a slider must not change the analysis (user report, V10)."""
    w, app = win
    from PySide6 import QtCore, QtGui, QtWidgets
    ev = lambda: QtGui.QWheelEvent(QtCore.QPointF(5, 5), QtCore.QPointF(5, 5), QtCore.QPoint(0, 0), QtCore.QPoint(0, -120),
                                   QtCore.Qt.MouseButton.NoButton, QtCore.Qt.KeyboardModifier.NoModifier,
                                   QtCore.Qt.ScrollPhase.NoScrollPhase, False)
    sp, cb = w.v['prominence'], w.engine
    slider = [s for s in w.findChildren(QtWidgets.QSlider) if s.value() == sp.value()][0]
    before = sp.value(), cb.currentText()
    for target in (sp, cb, slider):
        QtWidgets.QApplication.sendEvent(target, ev())
    assert (sp.value(), cb.currentText()) == before
    sp.stepUp()                                  # the + button still works
    assert sp.value() == before[0] + 1


def test_nothing_is_cut_on_any_page_or_tab(win):
    """A value field or a page wider than its panel is hidden on the right (the area threshold value was)."""
    from PySide6 import QtWidgets
    w, app = win
    cut = []
    for size in ((1600, 1000), (1280, 760)):
        w.resize(*size); w.show(); app.processEvents()
        for st in w.findChildren(QtWidgets.QStackedWidget):
            for i in range(st.count()):
                st.setCurrentIndex(i); app.processEvents()
                for tw in w.findChildren(QtWidgets.QTabWidget):
                    for j in range(tw.count()):
                        tw.setCurrentIndex(j); app.processEvents()
                        for area in w.findChildren(QtWidgets.QScrollArea):
                            inner = area.widget()
                            if inner is not None and area.isVisible() and \
                                    area.horizontalScrollBarPolicy() == sg_qt_policy() and \
                                    inner.minimumSizeHint().width() > area.viewport().width() + 1:
                                cut.append((size, tw.tabText(j), inner.minimumSizeHint().width(), area.viewport().width()))
                        for f in w.findChildren(QtWidgets.QAbstractSpinBox) + w.findChildren(QtWidgets.QLineEdit):
                            if f.isVisible() and not isinstance(f.parent(), QtWidgets.QAbstractSpinBox) and f.text() \
                                    and f.width() < f.fontMetrics().horizontalAdvance(f.text()) + 10:
                                cut.append((size, tw.tabText(j), f.text(), f.width()))
    assert not cut, cut


def sg_qt_policy():
    from PySide6.QtCore import Qt
    return Qt.ScrollBarPolicy.ScrollBarAlwaysOff


def test_drop_folder_or_images_on_the_granules_page_then_clear(win, tmp_path):
    import sg_qt
    w, app = win
    data = copy_example(tmp_path)
    assert w.drop_dataset([str(data)]) and len(w.pp) == len(sg_v4.scan(data)[0])
    before = sorted(p.name for p in data.rglob('*'))
    assert w.clear_dataset()
    assert w.pp == [] and w.folder is None and w.combo.count() == 0 and w.ftext.text() == 'No folder selected'
    assert sorted(p.name for p in data.rglob('*')) == before                      # nothing deleted
    one = sg_v4.scan(data)[0][0].signal
    assert w.drop_dataset([str(one)]) and w.folder == one.parent.resolve()       # an image: its folder
    assert sg_qt.dropped_folders([str(one), str(one.parent), str(tmp_path / 'missing')]) == [one.parent.resolve()]
    assert w.drop_dataset([]) is False


def test_the_separation_menu_alone_chooses_the_size_method(win):
    """V10.3: choosing Progressive split or Half-max in the menu is enough (no extra box to tick)."""
    import sg_qt
    import sg_v4
    w, app = win
    assert w.split_method.currentText() == sg_qt.NO_SPLIT
    s = w.settings()
    assert not s.split and sg_v4.selected_result(s) == 0
    for method, index in (('Watershed', 1), ('Progressive split', 2), (sg_v4.HALF_MAX, 3)):
        w.split_method.setCurrentText(method)
        s = w.settings()
        assert s.split and s.split_method == method and sg_v4.selected_result(s) == index
        assert w.view_boxes[1][0].currentText() == method
    w.reset()
    assert not w.settings().split
