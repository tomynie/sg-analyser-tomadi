"""The ground truth itself must be right before anything is tested against it."""
import numpy as np
from synthetic import Granule, disk_field, gaussian_field, disk


def test_disk_pixel_counts_are_exact():
    f = disk_field(granules=[Granule(20, 20, 3), Granule(40, 40, 1.5)], cells=[(1, (2, 62, 2, 62))])
    assert [t['pixels'] for t in f.truth] == [int(disk((64, 64), 20, 20, 3).sum()), int(disk((64, 64), 40, 40, 1.5).sum())]
    assert f.truth[0]['pixels'] == 29 and f.truth[1]['pixels'] == 9


def test_each_disk_has_one_unique_brightest_pixel():
    f = disk_field(granules=[Granule(20, 20, 3, value=150, peak=2)])
    assert f.a[20, 20] == 152 and (f.a == 152).sum() == 1
    assert f.a.dtype == np.uint8 and f.m.dtype == np.int32


def test_bridge_connects_two_disks_above_threshold():
    from scipy import ndimage as ndi
    f = disk_field(granules=[Granule(20, 15, 3), Granule(20, 40, 3)], bridges=[(0, 1, 60)])
    lab, n = ndi.label(f.a >= 50, np.ones((3, 3), bool))
    assert n == 1


def test_gaussian_field_is_deterministic():
    kw = dict(granules=[Granule(30, 30, 2, value=150)], cells=[(1, (5, 60, 5, 60))], seed=7)
    assert np.array_equal(gaussian_field(**kw).a, gaussian_field(**kw).a)
    assert not np.array_equal(gaussian_field(**kw).a, gaussian_field(**{**kw, 'seed': 8}).a)
