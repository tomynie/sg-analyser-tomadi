"""Native ImageJ bridge. Skipped without Fiji (set TOMADI_FIJI)."""
import os
import numpy as np
import pytest
import sg_detection as det
from conftest import EXAMPLE

pytestmark = pytest.mark.fiji


def test_smoke_single_spot(fiji_dir):
    exe, jar = det.find_fiji(fiji_dir)
    a = np.zeros((21, 21), np.uint8); a[10, 10] = 200
    assert det.native_cached(a.tobytes(), a.shape, 30, False, False, exe, jar, os.path.getmtime(jar)) == ((10, 10),)


def test_flat_image_has_no_maximum(fiji_dir):
    exe, jar = det.find_fiji(fiji_dir)
    a = np.full((16, 16), 7, np.uint8)
    assert det.native_cached(a.tobytes(), a.shape, 30, False, False, exe, jar, os.path.getmtime(jar)) == ()


def test_find_fiji_rejects_wrong_folder(tmp_path):
    with pytest.raises(ValueError):
        det.find_fiji(str(tmp_path))
    with pytest.raises(ValueError):
        det.find_fiji('')


@pytest.mark.slow
def test_parity_with_fiji_find_maxima_list_command(fiji_dir):
    """48 coordinate sets: 4 images x prominence 10/30/50 x strict x exclude edges."""
    import fiji_parity
    assert fiji_parity.main(fiji_dir, EXAMPLE) == 0
