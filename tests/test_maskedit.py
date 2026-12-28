"""V10.2 cell-mask corrections (sg_maskedit): the Cellpose GUI rules, saving with history, and the model list."""
import json
import shutil

import numpy as np
import pytest
import tifffile

import sg_cellpose
import sg_maskedit as me
import sg_v4
from conftest import ROOT

EXAMPLE = ROOT / 'EXAMPLE'


def square(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def test_draw_is_filled_and_cropped_like_cellpose():
    k = me.Mask(np.zeros((40, 40), np.uint16))
    a = k.draw(square(5, 5, 15, 15))
    assert a == 1 and (k.m == 1).sum() == 11 * 11
    b = k.draw(square(10, 10, 25, 25))                 # overlaps cell 1: cropped, cell 1 untouched
    assert b == 2 and (k.m == 1).sum() == 121 and not ((k.m == 2) & (k.m == 1)).any()
    assert k.draw(square(6, 6, 9, 9)) == 0             # entirely inside an existing cell: nothing drawn
    assert k.draw([(1, 1), (2, 2)]) == 0               # not a closed outline


def test_delete_restore_merge_undo_clear():
    k = me.Mask(np.zeros((30, 30), np.uint16))
    k.draw(square(2, 2, 8, 8))
    k.draw(square(12, 2, 18, 8))
    k.draw(square(2, 12, 8, 18))
    assert k.count() == 3
    assert k.delete(2) and k.count() == 2
    assert k.restore() and k.count() == 3 and (k.m == 2).sum() == 49    # Ctrl+Y
    assert k.merge(3, 1) and k.count() == 2 and (k.m == 1).sum() == 98  # lower label kept
    assert k.undo() and k.count() == 3
    assert k.clear() and k.count() == 0
    assert k.undo() and k.count() == 3
    assert not k.delete(0) and not k.merge(1, 1)


def test_outlines_and_relabel():
    m = np.zeros((10, 10), int)
    m[2:6, 2:6] = 7
    o = me.outlines(m)
    assert o[2, 2] and o[5, 5] and not o[3, 3] and not o[0, 0]
    r = me.relabel(np.array([[0, 7, 7], [3, 0, 9]]))
    assert sorted(np.unique(r)) == [0, 1, 2, 3]


def test_save_tif_keeps_history_and_is_verified(tmp_path):
    img = tmp_path / 'A_1.1_MERGED_MAX.tif'
    tifffile.imwrite(img, np.zeros((20, 20), np.uint16), imagej=True, resolution=(2.0, 2.0), metadata={'unit': 'micron'})
    mp = sg_cellpose.mask_path(img)
    m = np.zeros((20, 20), np.uint16)
    m[2:6, 2:6] = 1
    sg_cellpose.write_mask(mp, m, img)
    k = me.Mask(me.load(mp))
    k.draw(square(10, 10, 15, 15))
    old = me.save(mp, k.m, img)
    assert old.parent.name == me.HISTORY and np.array_equal(tifffile.imread(old), m)   # previous version kept
    assert me.load(mp).max() == 2 and tifffile.imread(mp).dtype == np.uint16
    with tifffile.TiffFile(mp) as f:
        assert f.pages[0].tags['XResolution'].value == f.pages[0].tags['XResolution'].value
    me.record(tmp_path, img, mp, 2, old)
    doc = json.loads((tmp_path / sg_cellpose.LOG).read_text(encoding='utf-8'))
    assert doc['corrections'][0]['cells'] == 2 and doc['corrections'][0]['previous_version'].startswith(me.HISTORY)


def test_save_npy_updates_masks_and_keeps_the_rest(tmp_path):
    p = tmp_path / 'X_seg.npy'
    m = np.zeros((12, 12), np.uint16)
    m[1:4, 1:4] = 1
    np.save(p, {'masks': m, 'outlines': m, 'filename': 'X.tif', 'diameter': 30.0}, allow_pickle=True)
    with pytest.raises(PermissionError):
        me.load(p, trusted=False)
    k = me.Mask(me.load(p))
    k.delete(1)
    me.save(p, k.m)
    d = np.load(p, allow_pickle=True).item()
    assert d['masks'].max() == 0 and d['filename'] == 'X.tif' and d['diameter'] == 30.0
    assert len(list((tmp_path / me.HISTORY).iterdir())) == 1


def test_history_folder_is_never_read_as_images(tmp_path):
    data = tmp_path / 'data'
    shutil.copytree(EXAMPLE, data)
    before, _ = sg_v4.scan(data)
    pair = before[0]
    (pair.mask.parent / me.HISTORY).mkdir()
    shutil.copy2(pair.signal, pair.mask.parent / me.HISTORY / (pair.signal.stem + '__2026.tif'))
    shutil.copy2(pair.mask, pair.mask.parent / me.HISTORY / pair.mask.name)
    after, log = sg_v4.scan(data)
    assert [p.signal for p in after] == [p.signal for p in before]
    assert not any(me.HISTORY in line for line in log)
    assert sg_cellpose.missing(data) == []


def test_model_list_and_hadi(tmp_path, monkeypatch):
    assert sg_cellpose.resolve_model('cpsam_v2 (Cellpose 4 default)') == 'cpsam_v2'
    assert sg_cellpose.resolve_model('cpsam (first version)') == 'cpsam'
    assert sg_cellpose.resolve_model('cpdino-vitb') == 'cpdino-vitb'
    assert sg_cellpose.resolve_model('Auto') == 'Auto'
    assert len(sg_cellpose.MODELS) == 5 and sg_cellpose.HADI in sg_cellpose.MODELS
    monkeypatch.setattr(sg_cellpose, 'hadi_candidates', lambda: [tmp_path / 'models' / sg_cellpose.HADI_FILE])
    with pytest.raises(FileNotFoundError):
        sg_cellpose.resolve_model(sg_cellpose.HADI)
    w = tmp_path / 'models' / sg_cellpose.HADI_FILE
    w.parent.mkdir()
    w.write_bytes(b'0' * 2_000_000)
    assert sg_cellpose.resolve_model(sg_cellpose.HADI) == str(w)
    (tmp_path / 'losses_train_losses.npy').write_bytes(b'0' * 2_000_000)      # a losses file is never taken for weights
    assert sg_cellpose.find_hadi(tmp_path / 'losses_train_losses.npy') == w


# ----- V10.3 tools
def two_cells():
    m = np.zeros((40, 60), np.int32)
    m[5:20, 5:25] = 1
    m[5:20, 35:55] = 2
    return me.Mask(m)


def test_brush_adds_to_a_cell_on_background_only_and_undo():
    k = two_cells()
    before = k.m.copy()
    assert k.paint([(25, 12), (35, 12)], 2, label=1) == 1                 # stroke from cell 1 into cell 2
    assert (k.m[(before == 2)] == 2).all()                                 # never takes a pixel from cell 2
    assert (k.m == 1).sum() > (before == 1).sum()
    assert k.paint([(30, 30)], 3) == 3                                      # label 0: a new cell
    assert k.undo() and k.undo() and (k.m == before).all()


def test_eraser_only_the_chosen_cell_when_given():
    k = two_cells()
    assert k.erase([(20, 12), (40, 12)], 2, label=2) > 0
    assert (k.m[5:20, 5:25] == 1).all()                                    # cell 1 untouched
    assert k.erase([(20, 12), (40, 12)], 2) > 0 and not (k.m[10:15, 22:25] == 1).all()


def test_cut_splits_a_cell_in_two_and_a_line_that_does_not_cross_changes_nothing():
    k = two_cells()
    assert k.cut((15, 0), (15, 39)) == 1                                   # vertical line through cell 1
    labs = set(np.unique(k.m[5:20, 5:25])) - {0}
    assert len(labs) == 2 and (k.m[5:20, 35:55] == 2).all()
    k2 = two_cells()
    assert k2.cut((10, 8), (14, 8)) == 0 and not k2.undo_stack             # stays inside: no split, no change


def test_clean_fills_holes_removes_strays_and_tiny_cells():
    k = two_cells()
    k.m[10:13, 10:13] = 0                                                  # hole in cell 1
    k.m[30:33, 5:8] = 1                                                    # stray piece of cell 1
    k.m[35:37, 50:52] = 3                                                  # tiny cell
    filled, pieces, small = k.clean(min_area=20)
    assert (filled, pieces, small) == (9, 1, 1)
    assert (k.m[5:20, 5:25] == 1).all() and not (k.m == 3).any() and not (k.m[30:33, 5:8]).any()
    assert k.clean(min_area=20) == (0, 0, 0)
