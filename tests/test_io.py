"""File discovery (scan/classify), metadata parsing and input validation (load)."""
from pathlib import Path
import numpy as np
import pytest
import tifffile as tif
from PIL import Image
import sg_v4
import sg_experiments as exp


# ---------- classify / scan ----------

@pytest.mark.parametrize('stem,expected', [
    ('Ctrl 1.2_G3BP1_MAX', ('ctrl_1.2', 'g3bp1')),
    ('Ctrl 1.2_MERGED_MAX', ('ctrl_1.2', 'merged')),
    ('Ctrl-1.2_merge_max', ('ctrl_1.2', 'merged')),
    ('ALA_1.1_001', ('ala_1.1_001', 'generic')),
    ('Ctrl 1.2_DAPI_MAX', ('ctrl_1.2', 'ignore')),
    ('Ctrl 1.2_Original_ZStack', ('ctrl_1.2', 'ignore')),
    ('Ctrl 1.2 (1)', ('ctrl_1.2_(1)', 'ignore')),
    ('Ctrl 1.2_threshold', ('ctrl_1.2_threshold', 'ignore')),
])
def test_classify(stem, expected):
    assert sg_v4.classify(stem) == expected


def touch(root, rel):
    p = Path(root) / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b'')
    return p


def test_scan_pairs_priorities_and_reports(tmp_path):
    for rel in ['Ctrl 1.2_G3BP1_MAX.tif', 'Ctrl 1.2_MERGED_MAX.tif', 'Ctrl 1.2_MERGED_MAX_seg.npy',
                'Ala/Ala 1.1.tif', 'Ala/Ala 1.1_seg.npy', 'Ala/Ala 1.1_cp_masks.png',
                'Pro 2.1.tif',
                'Gly 1.1.tif', 'Gly_1.1.tiff', 'Gly 1.1_seg.npy',
                'Val 1.1 (1).tif', 'Val 1.1_DAPI_MAX.tif',
                'SG_V6_old/Thr 1.1.tif', 'SG_V6_old/Thr 1.1_seg.npy', 'Control_images/x.tif',
                'Thr/Thr 3.1.tif', 'Other/Thr 3.1_seg.npy']:
        touch(tmp_path, rel)
    pairs, log = sg_v4.scan(tmp_path)
    got = {p.key: (p.signal.name, p.mask.name, p.source) for p in pairs}
    assert got == {
        'Ala/ala_1.1': ('Ala 1.1.tif', 'Ala 1.1_seg.npy', 'generic'),
        'ctrl_1.2': ('Ctrl 1.2_G3BP1_MAX.tif', 'Ctrl 1.2_MERGED_MAX_seg.npy', 'g3bp1'),
    }
    text = '\n'.join(log)
    assert 'AMBIGUOUS | gly_1.1' in text                     # two images, never chosen arbitrarily
    assert 'IGNORE | pro_2.1 | missing mask' in text
    assert 'IGNORE | Thr/thr_3.1 | missing mask' in text      # mask in another folder: not paired
    assert 'INFO | Ala/ala_1.1 | NPY mask preferred' in text
    assert 'SG_V6_old' not in text and 'Control_images' not in text


def test_scan_example_is_deterministic(example_pairs):
    pairs, log = example_pairs
    assert [p.key for p in pairs] == ['Alanine/ala_1.1_001', 'Alanine/ala_1.1_002', 'Alanine/ala_1.2_003', 'Alanine/ala_1.2_004']
    assert all(line.startswith('OK |') for line in log)


@pytest.mark.parametrize('name,expected', [
    ('Ctrl 2.3_G3BP1_MAX.tif', ('2', '3')),
    ('Ctrl_2.3.tif', ('2', '3')),
    ('Alanine/ALA_1.2_003.tif', ('1', '2')),
    ('Control 10.02 bis.tif', ('10', '2')),
    ('Ctrl1.2.tif', ('', '')),              # no separator: not guessed
    ('AA-Gln 1.1.tif', ('', '')),           # two-word prefix: not guessed
    ('Ctrl 2024.11.09.tif', ('2024', '11')),  # V7 limitation: a date is read as well/photo
])
def test_well_photo_parser(name, expected):
    assert exp.well_photo(name) == expected


# ---------- load ----------

def pair(tmp_path, a, m, name='Img 1.1', mask_ext='_seg.npy', source='generic', **tifkw):
    sig = tmp_path / f'{name}.tif'
    tif.imwrite(sig, a, **tifkw)
    mp = tmp_path / f'{name}{mask_ext}'
    if mask_ext == '_seg.npy':
        np.save(mp, {'masks': m}, allow_pickle=True)
    else:
        Image.fromarray(m).save(mp)
    return sg_v4.Pair(name, sig, mp, source)


CAL = dict(imagej=True, resolution=(1 / 0.5, 1 / 0.25), metadata={'unit': 'micron'})


@pytest.fixture
def img():
    a = np.random.default_rng(0).integers(0, 255, (32, 40), dtype=np.uint8)
    m = np.zeros((32, 40), np.uint16); m[2:15, 2:20] = 1; m[16:30, 5:35] = 2
    return a, m


def test_load_yx_reads_calibration(tmp_path, img):
    a, m = img
    a2, m2, sx, sy = sg_v4.load(pair(tmp_path, a, m, **CAL), sg_v4.Settings())
    assert np.array_equal(a2, a) and np.array_equal(m2, m) and m2.dtype == np.int32
    assert (sx, sy) == pytest.approx((0.5, 0.25))


def test_load_override_calibration(tmp_path, img):
    a, m = img
    assert sg_v4.load(pair(tmp_path, a, m, **CAL), sg_v4.Settings(pixel_um=0.3))[2:] == (0.3, 0.3)


def test_load_cyx_selects_channel(tmp_path, img):
    a, m = img
    stack = np.stack([a, 255 - a])
    p = pair(tmp_path, stack, m, imagej=True, resolution=(2, 2), metadata={'unit': 'micron', 'axes': 'CYX'})
    assert np.array_equal(sg_v4.load(p, sg_v4.Settings(channel=2))[0], 255 - a)
    assert np.array_equal(sg_v4.load(p, sg_v4.Settings(channel=1))[0], a)
    with pytest.raises(ValueError, match='Channel 3 absent'):
        sg_v4.load(p, sg_v4.Settings(channel=3))


def test_load_rejects_multichannel_g3bp1_file(tmp_path, img):
    a, m = img
    p = pair(tmp_path, np.stack([a, a]), m, source='g3bp1', imagej=True, metadata={'unit': 'micron', 'axes': 'CYX'})
    with pytest.raises(ValueError, match='Unsupported format'):
        sg_v4.load(p, sg_v4.Settings())


@pytest.mark.parametrize('bad,match', [
    (lambda a: a.astype(np.uint16) * 100, 'Not 8-bit'),
    (lambda a: np.stack([a, a, a], -1), 'Unsupported format'),
])
def test_load_rejects_unsupported_pixels(tmp_path, img, bad, match):
    a, m = img
    with pytest.raises(ValueError, match=match):
        sg_v4.load(pair(tmp_path, bad(a), m, **CAL), sg_v4.Settings())


def test_load_requires_calibration(tmp_path, img):
    a, m = img
    with pytest.raises(ValueError, match='Missing TIFF calibration'):
        sg_v4.load(pair(tmp_path, a, m), sg_v4.Settings())


@pytest.mark.parametrize('mask', [
    np.zeros((32, 40), np.uint16),                          # no cells
    np.ones((31, 40), np.uint16),                           # wrong shape
    np.full((32, 40), 0.5, np.float32),                     # not integer labels
])
def test_load_rejects_invalid_masks(tmp_path, img, mask):
    a, _ = img
    with pytest.raises(ValueError, match='Invalid or empty mask'):
        sg_v4.load(pair(tmp_path, a, mask, **CAL), sg_v4.Settings())


def test_load_rejects_binary_exported_mask(tmp_path, img):
    a, _ = img
    m = np.zeros((32, 40), np.uint8); m[2:10, 2:10] = 255; m[20:30, 20:30] = 255
    with pytest.raises(ValueError, match='Binary mask'):
        sg_v4.load(pair(tmp_path, a, m, mask_ext='_cp_masks.png', **CAL), sg_v4.Settings())
