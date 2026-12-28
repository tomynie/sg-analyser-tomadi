"""V10.2: Leica .lif -> one folder per condition (sg_lif) and the page "① Microscope (.lif)" (sg_lif_qt).
A small .lif is written here byte by byte (published layout), so the values of every pixel are known."""
import csv
import json
import os
import struct
import time
from pathlib import Path

import numpy as np
import pytest
import tifffile

import sg_lif
import sg_v4

# Optional check against a real Leica file and the TIFFs Fiji exported from it (not distributed):
# set TOMADI_TEST_LIF to the .lif file and TOMADI_TEST_LIF_FIJI to the folder of Fiji exports.
LAB_LIF = Path(os.environ.get('TOMADI_TEST_LIF', '__missing__.lif'))
LAB_FIJI = Path(os.environ.get('TOMADI_TEST_LIF_FIJI', '__missing__'))


def write_lif(path, images, extra_dims=None):
    """images: {name: uint8 array (Z, C, Y, X)}. Leica layout: x fastest, then y, then channel, then z."""
    elems, data = [], []
    for k, (name, a) in enumerate(images.items(), 1):
        nz, nc, ny, nx = a.shape
        chans = ''.join(f'<ChannelDescription Resolution="8" LUTName="{"Green" if c == 1 else "Gray"}" '
                        f'BytesInc="{c * nx * ny}"/>' for c in range(nc))
        dims = (f'<DimensionDescription DimID="1" NumberOfElements="{nx}" Length="{(nx - 1) * 0.5e-6}" BytesInc="1"/>'
                f'<DimensionDescription DimID="2" NumberOfElements="{ny}" Length="{(ny - 1) * 0.5e-6}" BytesInc="{nx}"/>'
                f'<DimensionDescription DimID="3" NumberOfElements="{nz}" Length="{(nz - 1) * 0.4e-6}" BytesInc="{nx * ny * nc}"/>')
        if extra_dims and name in extra_dims:
            dims += extra_dims[name]
        raw = np.ascontiguousarray(a).tobytes()
        elems.append(f'<Element Name="{name}"><Data><Image><ImageDescription><Channels>{chans}</Channels><Dimensions>{dims}'
                     f'</Dimensions></ImageDescription></Image></Data><Memory Size="{len(raw)}" MemoryBlockID="MemBlock_{k}"/>'
                     f'<Children/></Element>')
        data.append((f'MemBlock_{k}', raw))
    xml = ('<LMSDataContainerHeader Version="2"><Element Name="12.9.2026 As "><Data><Experiment/></Data>'
           '<Memory Size="0" MemoryBlockID="MemBlock_0"/><Children>' + ''.join(elems) + '</Children></Element></LMSDataContainerHeader>')
    out = bytearray()
    x = xml.encode('utf-16-le')
    out += struct.pack('<ii', 0x70, len(x) + 5) + b'\x2a' + struct.pack('<i', len(xml)) + x
    for key, raw in [('MemBlock_0', b'')] + data:
        k = key.encode('utf-16-le')
        out += struct.pack('<ii', 0x70, 0) + b'\x2a' + struct.pack('<q', len(raw)) + b'\x2a' + struct.pack('<i', len(key)) + k + raw
    Path(path).write_bytes(bytes(out))
    return path


def stack(seed, nz=3, ny=6, nx=8):
    return np.random.default_rng(seed).integers(0, 256, (nz, 2, ny, nx), dtype=np.uint8)


@pytest.fixture
def lif(tmp_path):
    imgs = {'Ctrl 1.1': stack(1), 'Ctrl 1.2 ': stack(2), 'Gly 1.1': stack(3), 'Glu 1.1': stack(4)}
    (tmp_path / 'raw').mkdir()
    return write_lif(tmp_path / 'raw' / '12.9.2026 As .lif', imgs), imgs


def test_reader_gives_the_pixels_unchanged(lif):
    path, imgs = lif
    found, version = sg_lif.images(path)
    assert version == 2 and [i.name for i in found] == ['Ctrl 1.1', 'Ctrl 1.2', 'Gly 1.1', 'Glu 1.1']   # trailing space gone
    offsets = sg_lif.blocks(path, version)
    for img, a in zip(found, imgs.values()):
        assert np.array_equal(sg_lif.pixels(path, img, offsets), a)
    assert found[0].pixel_um() == pytest.approx(0.5) and found[0].pixel_um('z') == pytest.approx(0.4)
    assert sg_lif.g3bp1_channel(found[0]) == 1                                  # the green channel


def test_split_one_folder_per_condition_dated_and_ready_for_tomadi(lif, tmp_path):
    path, imgs = lif
    with pytest.raises(ValueError, match='Glu 1.1'):                           # Glu: Glutamine or Glutamate? never guessed
        sg_lif.split(path, custom={})
    root, folders, summary = sg_lif.split(path, conditions={'Glu 1.1': 'Glutamine'}, custom={})
    assert root == path.parent / '12.9.2026 As'
    assert {c: f.name for c, f in folders.items()} == {'Control': 'Control 12.9.2026 As', 'Glycine': 'Glycine 12.9.2026 As',
                                                       'Glutamine': 'Glutamine 12.9.2026 As'}
    ctrl = folders['Control']
    assert sorted(p.name for p in ctrl.glob('*.tif')) == sorted(
        f'Ctrl 1.{k}_{kind}_12.9.2026 As.tif' for k in (1, 2) for kind in sg_lif.KINDS)
    a = imgs['Ctrl 1.1']
    with tifffile.TiffFile(ctrl / 'Ctrl 1.1_MERGED_MAX_12.9.2026 As.tif') as t:
        assert np.array_equal(t.asarray(), a.max(axis=0)) and t.imagej_metadata['mode'] == 'composite'
        xres = t.pages[0].tags['XResolution'].value
        assert xres[0] / xres[1] == pytest.approx(2.0)                          # 0.5 µm per pixel
    assert np.array_equal(tifffile.imread(ctrl / 'Ctrl 1.1_G3BP1_MAX_12.9.2026 As.tif'), a.max(axis=0)[1])
    assert np.array_equal(tifffile.imread(ctrl / 'Ctrl 1.1_ORIGINAL_ZSTACK_12.9.2026 As.tif'), a)
    # Tomadi reads them: pairs once a mask exists, conditions from conditions.csv (Glu asked only once)
    for f in root.rglob('*_MERGED_MAX_*.tif'):
        tifffile.imwrite(f.with_name(f.stem + '_cp_masks.tif'), np.ones((6, 8), np.uint16))
    pairs, _ = sg_v4.scan(root)
    assert len(pairs) == 4 and all(p.source == 'g3bp1' for p in pairs)
    det = sg_v4.detect_conditions(root, pairs, custom={})
    assert sorted(d.condition for d in det.values()) == ['Control', 'Control', 'Glutamine', 'Glycine']
    alone = sg_v4.detect_conditions(folders['Glutamine'], sg_v4.scan(folders['Glutamine'])[0], custom={})
    assert [d.condition for d in alone.values()] == ['Glutamine']
    assert sg_v4.stress_hints(root, pairs) == {'Sodium arsenite (As)'}
    info = json.loads((root / 'tomadi_lif_import.json').read_text(encoding='utf-8'))
    assert info['source'] == str(path) and len(info['images']) == 4
    assert next(x for x in info['images'] if x['image'] == 'Glu 1.1')['condition_found_by'] == 'user'
    # never overwritten: a second split makes a new folder
    root2, _, _ = sg_lif.split(path, conditions={'Glu 1.1': 'Glutamine'}, custom={})
    assert root2.name == '12.9.2026 As (2)'


def test_images_that_cannot_be_split_are_listed_not_guessed(tmp_path):
    path = write_lif(tmp_path / 'x.lif', {'Ctrl 1.1': stack(1), 'Pro 1.1': stack(2)},
                     extra_dims={'Pro 1.1': '<DimensionDescription DimID="4" NumberOfElements="5" Length="1" BytesInc="0"/>'})
    rows, skipped = sg_lif.plan(path, {})
    assert [i.name for i, _ in rows] == ['Ctrl 1.1'] and skipped[0].name == 'Pro 1.1' and '5 t' in skipped[0].problem
    bad = tmp_path / 'y.lif'
    bad.write_bytes(b'PK\x03\x04' * 10)
    with pytest.raises(ValueError, match='Not a Leica'):
        sg_lif.images(bad)


@pytest.mark.skipif(not LAB_LIF.exists(), reason='lab file not on this computer')
def test_same_pixels_as_the_lab_fiji_exports():
    found, v = sg_lif.images(LAB_LIF)
    off = sg_lif.blocks(LAB_LIF, v)
    n = 0
    for img in found:
        ref = {k: LAB_FIJI / f'{img.name}_{k}.tif' for k in sg_lif.KINDS}
        if not all(p.exists() for p in ref.values()):
            continue
        d = sg_lif.pixels(LAB_LIF, img, off)
        assert np.array_equal(tifffile.imread(ref['ORIGINAL_ZSTACK']), d)
        assert np.array_equal(tifffile.imread(ref['MERGED_MAX']), d.max(0))
        assert np.array_equal(tifffile.imread(ref['G3BP1_MAX']), d.max(0)[sg_lif.g3bp1_channel(img)])
        n += 1
    assert n >= 5


# ----- the page (PySide6)
def test_microscope_page_then_cells(lif, tmp_path, monkeypatch):
    os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
    pytest.importorskip('PySide6')
    import sg_qt
    from PySide6 import QtWidgets
    monkeypatch.setattr(sg_qt.Path, 'home', lambda: tmp_path)
    said = []
    monkeypatch.setattr(QtWidgets.QMessageBox, 'question', lambda p, title, text, *a, **k: said.append((title, text))
                        or QtWidgets.QMessageBox.StandardButton.Yes)
    for kind in ('information', 'warning', 'critical'):
        monkeypatch.setattr(QtWidgets.QMessageBox, kind, lambda *a, kind=kind, **k: said.append((kind, a[2])))
    app = sg_qt.app()
    w = sg_qt.MainWindow(ask_trusted=False)
    try:
        assert [b.text().split()[0] for b in w.mode_buttons] == ['①', '②', '③', '④']
        w.mode_buttons[0].click()
        page = w.lif_page
        assert w.stack.currentWidget() is page
        path, _ = lif
        assert page.load(path)
        assert page.table.rowCount() == 4 and 'to choose' in page.summary.text()
        assert page.channel.currentData() == 1
        import sg_lif_qt
        monkeypatch.setattr(sg_lif_qt, 'choose_conditions', lambda parent, rows, chosen=None, always=False: {'Glu 1.1': 'Glutamine'})
        assert page.start()
        end = time.time() + 60
        while page.busy:
            assert time.time() < end
            app.processEvents()
            time.sleep(.02)
        assert said and said[-1][0] == 'Next step'                       # proposes the cells right away
        assert w.stack.currentWidget() is w.cells_page and w.mode_buttons[1].isChecked()
        cells = w.cells_page
        assert len(cells.sources.folders) == 3 and len(cells.todo) == 4   # 4 merged images to segment, in place
        # the same .lif dropped in Full automatic: split, folders added
        root = w.auto_page.sources.add_lif(path)
        assert root.name == '12.9.2026 As (2)' and len(w.auto_page.sources.folders) == 3
    finally:
        w.close()


def test_conditions_table_for_a_lif(lif, tmp_path, monkeypatch):
    """The real Conditions table opens on the unclear names (Glu) and its choice is kept for the split."""
    pytest.importorskip('PySide6')
    import sg_qt, sg_lif_qt
    from PySide6 import QtWidgets
    monkeypatch.setattr(sg_qt.Path, 'home', lambda: tmp_path)
    sg_qt.app()
    seen = {}

    def accept(dlg):
        seen['rows'] = len(dlg.rows)
        dlg.changes = {'Glu 1.1': 'Glutamine'}
        return QtWidgets.QDialog.DialogCode.Accepted
    monkeypatch.setattr(sg_qt.ConditionsDialog, 'exec', accept)
    rows, _ = sg_lif.plan(lif[0], {})
    assert sg_lif_qt.choose_conditions(None, rows) == {'Glu 1.1': 'Glutamine'} and seen['rows'] >= 1
