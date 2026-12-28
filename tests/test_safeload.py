"""P0.5: Cellpose _seg.npy files are loaded without executing pickled code."""
import os
import pickle
from pathlib import Path
import numpy as np
import pytest
import sg_safeload
from sg_safeload import UnsafeMaskFile, load_cellpose_masks
from conftest import ROOT

SEG_FILES = sorted((ROOT / 'EXAMPLE').rglob('*_seg.npy'))


@pytest.mark.skipif(not SEG_FILES, reason='no _seg.npy in EXAMPLE')
@pytest.mark.parametrize('path', SEG_FILES, ids=lambda p: p.name)
def test_example_masks_identical_to_np_load(path):
    ref = np.asarray(np.load(path, allow_pickle=True).item()['masks'])
    got = load_cellpose_masks(path)
    assert got.dtype == ref.dtype and np.array_equal(got, ref)


def test_cellpose_like_dict_loads(tmp_path):
    masks = np.arange(12, dtype=np.uint16).reshape(3, 4)
    d = {'masks': masks, 'outlines': masks > 5, 'filename': 'x.tif', 'ismanual': np.array([True, False]),
         'colors': np.zeros((2, 3), np.uint8), 'diameter': np.float64(30.0), 'flows': [masks, None, (1, 2.5)]}
    np.save(tmp_path / 'a_seg.npy', d, allow_pickle=True)
    assert np.array_equal(load_cellpose_masks(tmp_path / 'a_seg.npy'), masks)
    full = sg_safeload.load_npy_dict(tmp_path / 'a_seg.npy')
    assert full['diameter'] == 30.0 and full['flows'][2] == (1, 2.5)


class Evil:
    def __reduce__(self):
        return (os.system, ('echo PWNED > "{}"'.format(Evil.marker),))


def test_malicious_pickle_refused_and_not_executed(tmp_path):
    Evil.marker = tmp_path / 'pwned.txt'
    np.save(tmp_path / 'evil_seg.npy', {'masks': np.zeros((2, 2), np.uint16), 'x': Evil()}, allow_pickle=True)
    with pytest.raises(UnsafeMaskFile, match='refused object .*system'):
        load_cellpose_masks(tmp_path / 'evil_seg.npy')
    assert not Evil.marker.exists()


@pytest.mark.parametrize('payload', [pickle.dumps(Path('x')), b'not a pickle'])
def test_other_objects_and_garbage_refused(tmp_path, payload):
    p = tmp_path / 'bad_seg.npy'
    with open(p, 'wb') as f:
        np.lib.format.write_array_header_1_0(f, {'descr': '|O', 'fortran_order': False, 'shape': ()})
        f.write(payload)
    with pytest.raises(UnsafeMaskFile):
        load_cellpose_masks(p)


def test_plain_array_npy_and_missing_masks_are_explicit_errors(tmp_path):
    np.save(tmp_path / 'arr.npy', np.zeros((3, 3), np.uint16))
    with pytest.raises(UnsafeMaskFile, match='expected a Cellpose dict'):
        load_cellpose_masks(tmp_path / 'arr.npy')
    np.save(tmp_path / 'nomask_seg.npy', {'outlines': np.zeros(2)}, allow_pickle=True)
    with pytest.raises(ValueError, match='no "masks" entry'):
        load_cellpose_masks(tmp_path / 'nomask_seg.npy')


def test_truncated_file_is_unsafe_mask_error(tmp_path):
    (tmp_path / 'x_seg.npy').write_bytes(b'garbage')
    with pytest.raises(UnsafeMaskFile, match='not a valid .npy file'):
        load_cellpose_masks(tmp_path / 'x_seg.npy')
