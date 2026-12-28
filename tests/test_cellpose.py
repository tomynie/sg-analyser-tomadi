"""V10 optional Cellpose module (sg_cellpose): finds images without a mask, writes masks that scan pairs and that give
the same analysis as the original mask, never replaces a file, records versions and settings. A stand-in model is used,
so these tests do not need Cellpose; the last one uses the real Cellpose when it is installed."""
import json
import shutil

import numpy as np
import pytest
import tifffile as tif

import sg_cellpose as cp
import sg_safeload
import sg_v4
from conftest import ROOT

EXAMPLE = ROOT / 'EXAMPLE'
S = sg_v4.Settings(prominence=3, engine='Local multiscale')


class Stand_in:
    """Returns given masks, with the same eval() signature style as Cellpose 4."""
    def __init__(self, masks):
        self.masks, self.calls = masks, []

    def eval(self, image, channel_axis=None, do_3D=False, diameter=None, flow_threshold=None, cellprob_threshold=None,
             normalize=None, niter=None, min_size=None, batch_size=None):
        self.calls.append((image.shape, image.dtype, float(image.max())))
        return self.masks.pop(0), None


def without_one_mask(tmp_path):
    data = tmp_path / 'data'
    shutil.copytree(EXAMPLE, data)
    npy = data / 'Alanine' / 'ALA_1.1_001_seg.npy'
    original = sg_safeload.load_cellpose_masks(npy)
    npy.unlink()
    return data, original


def test_example_has_no_missing_mask():
    assert cp.missing(EXAMPLE) == []


def test_mask_written_is_paired_and_gives_the_same_analysis(tmp_path):
    data, original = without_one_mask(tmp_path)
    todo = cp.missing(data)
    assert [p.name for p in todo] == ['ALA_1.1_001.tif']
    seg = cp.Segmenter({}, model=Stand_in([original.copy()]))
    rec = cp.run(data, todo, segmenter=seg)
    assert rec['images'][0]['status'] == 'done' and rec['images'][0]['cells'] == len(np.unique(original)) - 1
    mask = data / 'Alanine' / 'ALA_1.1_001_cp_masks.tif'
    assert mask.is_file() and tif.imread(mask).dtype == np.uint16
    assert cp.missing(data) == []
    pp, log = sg_v4.scan(data)
    p = next(x for x in pp if x.signal.name == 'ALA_1.1_001.tif')
    assert p.mask == mask
    ref = next(x for x in sg_v4.scan(EXAMPLE)[0] if x.signal.name == 'ALA_1.1_001.tif')
    a, m, sx, sy = sg_v4.load(p, S)
    a0, m0, sx0, sy0 = sg_v4.load(ref, S)
    assert (sx, sy) == (sx0, sy0) and np.array_equal(m > 0, m0 > 0)
    d, d0 = sg_v4.compute(a, m, sx, sy, S, 'x'), sg_v4.compute(a0, m0, sx0, sy0, S, 'x')
    assert d['results'][0][-1] == d0['results'][0][-1]
    doc = json.loads((data / cp.LOG).read_text(encoding='utf-8'))
    r = doc['runs'][-1]
    assert r['settings'] == cp.DEFAULTS and r['images'][0]['mask_sha256'] == cp.sha256(mask)


def test_same_image_preparation_as_the_lab_tool(tmp_path):
    data, original = without_one_mask(tmp_path)
    model = Stand_in([original.copy()])
    cp.run(data, cp.missing(data), segmenter=cp.Segmenter({}, model=model))
    shape, dtype, top = model.calls[0]
    assert shape[-1] == 3 and dtype == np.float32 and top == 255.0          # YXC, padded to 3 channels, 0-255


def test_existing_mask_is_never_replaced_and_errors_are_reported(tmp_path):
    data, original = without_one_mask(tmp_path)
    target = data / 'Alanine' / 'ALA_1.1_001_cp_masks.tif'
    with pytest.raises(FileExistsError):
        target.write_bytes(b'x')
        cp.write_mask(target, original, data / 'Alanine' / 'ALA_1.1_001.tif')
    assert target.read_bytes() == b'x'
    target.unlink()
    rec = cp.run(data, cp.missing(data), segmenter=cp.Segmenter({}, model=Stand_in([np.zeros((3, 3), np.uint16)])))
    assert rec['images'][0]['status'] == 'error' and 'differs from image' in rec['images'][0]['error']
    assert not target.exists() and 'Error:' in cp.summary(rec)


def test_zstack_refused_and_settings_validated(tmp_path):
    z = tmp_path / 'stack.tif'
    tif.imwrite(z, np.zeros((5, 32, 32), np.uint8), imagej=True, metadata={'axes': 'ZYX'})
    with pytest.raises(ValueError, match='2D projection'):
        cp.read_image(z)
    assert cp.clean({'diameter': ''})['diameter'] is None and cp.clean({'diameter': '30'})['diameter'] == 30.0
    for bad in ({'lower': 50, 'upper': 10}, {'niter': 0}, {'diameter': -1}, {'device': 'TPU'}):
        with pytest.raises(ValueError):
            cp.clean(bad)


@pytest.mark.slow
def test_real_cellpose_on_one_example_image(tmp_path):
    """Real model (skipped without Cellpose; about 2 min per image on CPU, plus the model download the first time).
    Not a parity claim. Measured 2026-12-08 (Cellpose 4.2.1, CPU): 25 cells vs 26 in the lab mask, 99 % of Cellpose's
    cell area inside lab cells, but tighter cells (21 % vs 31 % of the image), so fewer granules counted (docs/CELLPOSE.md).
    Checked here: about the same cells, none invented."""
    ok, why = cp.available()
    if not ok:
        pytest.skip(why)
    data, original = without_one_mask(tmp_path)
    rec = cp.run(data, cp.missing(data), {'device': 'CPU'})
    e = rec['images'][0]
    assert e['status'] == 'done' and e['cells'] > 0, e
    m = tif.imread(data / e['mask'])
    n_lab = len(np.unique(original)) - 1
    assert abs(e['cells'] - n_lab) <= .2 * n_lab, (e['cells'], n_lab)
    inside = ((m > 0) & (original > 0)).sum() / (m > 0).sum()
    assert inside > .95, inside


def test_classic_window_offers_cellpose_then_opens_the_dataset(tmp_path, monkeypatch):
    """Classic (Tk) interface: an image without mask -> offer -> segmentation -> the dataset reopens with every image."""
    tk = pytest.importorskip('tkinter')
    from tkinter import filedialog, messagebox, ttk
    data, original = without_one_mask(tmp_path)

    class Model:
        def eval(self, image, **k):
            return original.copy(), None
    monkeypatch.setattr(cp, 'available', lambda: (True, 'stand-in'))
    real = cp.Segmenter
    monkeypatch.setattr(cp, 'Segmenter', lambda cfg, model=None: real(cfg, model=Model()))
    asked, info = [], []
    monkeypatch.setattr(filedialog, 'askdirectory', lambda **k: str(data))
    monkeypatch.setattr(messagebox, 'askyesno', lambda title, *a, **k: asked.append(title) or True)
    monkeypatch.setattr(messagebox, 'showinfo', lambda title, *a, **k: info.append(title))
    for f in ('showwarning', 'showerror'):
        monkeypatch.setattr(messagebox, f, lambda *a, **k: info.append('ERROR ' + str(a)))
    state = {'errors': [], 'pairs': None}
    orig = tk.Tk.mainloop

    def widgets(w):
        yield w
        for c in w.winfo_children():
            yield from widgets(c)

    def script(root):
        root.report_callback_exception = lambda *e: state['errors'].append(''.join(__import__('traceback').format_exception(*e)))
        combo = lambda: next(w for w in widgets(root) if isinstance(w, ttk.Combobox) and w.cget('width') == 55)

        def tick(n=0):
            vals = root.tk.splitlist(combo().cget('values'))
            if len(vals) == 4 and 'Cellpose' in info:
                state['pairs'] = len(vals)
                root.destroy()
            elif n > 1200:
                root.destroy()
            else:
                root.after(100, tick, n + 1)
        root.after(500, tick)

    def mainloop(self, *a):
        script(self)
        orig(self, *a)
    monkeypatch.setattr(tk.Tk, 'mainloop', mainloop)
    sg_v4.gui()
    assert not state['errors'], '\n'.join(state['errors'])
    assert state['pairs'] == 4 and 'Cell masks' in asked, (asked, info)
    assert (data / 'Alanine' / 'ALA_1.1_001_cp_masks.tif').is_file()
