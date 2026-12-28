"""V10.3 Progressive split V2 (sg_progressive.own_level_component): the user's threshold ladder for the
separation, each granule's own threshold for the size. Known-truth checks."""
import numpy as np
import pytest
from scipy import ndimage as ndi

import sg_area_methods as am
import sg_progressive as sp
import sg_v4

THR = 45


def scene(granules, size=48, cyto=20, blur=1.0, seed=0):
    """One cell; granules = [(y, x, radius, brightness)] as flat disks, blurred, with a little noise."""
    yy, xx = np.mgrid[:size, :size]
    m = np.zeros((size, size), np.int32)
    m[2:-2, 2:-2] = 1
    obj = np.where(m > 0, cyto, 0).astype(float)
    truth = []
    for y, x, r, v in granules:
        d = (yy - y) ** 2 + (xx - x) ** 2 <= r * r
        obj[d] = np.maximum(obj[d], cyto + v)
        truth.append(int(d.sum()))
    img = ndi.gaussian_filter(obj, blur) + np.random.default_rng(seed).normal(0, 1.0, obj.shape)
    return np.clip(np.rint(img), 0, 255).astype(np.uint8), m, np.array([(y, x) for y, x, _, _ in granules]), truth


def areas(fn, a, m, peaks, thr=THR):
    res = fn(a, m, thr, peaks)
    return [res[k][0] for k in range(len(peaks))]


def test_a_bright_granule_no_longer_looks_bigger():
    # same true size (radius 3), brightness 60 and 200
    for fn, limit in ((am.progressive_v2, 1.3), (am.conservative, None)):
        dim = areas(fn, *scene([(24, 24, 3, 60)])[:3])[0]
        bright = areas(fn, *scene([(24, 24, 3, 200)])[:3])[0]
        if limit:
            assert bright / dim < limit
        else:
            assert bright / dim > 1.5                       # what the fixed threshold does


def test_area_hardly_depends_on_the_threshold_chosen():
    a, m, pk, truth = scene([(20, 20, 3, 150), (26, 25, 2.5, 120)])
    v2 = [sum(areas(am.progressive_v2, a, m, pk, thr)) for thr in (35, 55)]
    ws = [sum(areas(am.watershed_split, a, m, pk, thr)) for thr in (35, 55)]
    assert abs(v2[0] - v2[1]) / v2[1] < .1
    assert abs(ws[0] - ws[1]) / ws[1] > .25


def test_close_to_the_true_size_in_a_touching_pair():
    a, m, pk, truth = scene([(20, 20, 3, 150), (20, 27, 3, 150)])
    got = areas(am.progressive_v2, a, m, pk)
    assert all(abs(g / t - 1) < .3 for g, t in zip(got, truth)), (got, truth)
    old = areas(am.watershed_split, a, m, pk)
    assert all(o / t > 1.4 for o, t in zip(old, truth)), (old, truth)


def test_a_cluster_is_not_abandoned_when_a_weak_peak_vanishes_first():
    # a weak granule on the flank of a bright one, a second bright one beside: no single level isolates all three
    a, m, pk, truth = scene([(24, 16, 3, 200), (24, 21, 2, 80), (24, 30, 3, 200)], blur=1.2)
    old = areas(am.progressive, a, m, pk)
    new = am.progressive_v2(a, m, THR, pk)
    assert old[0] is None and old[1] is None                # the current method gives up on that cluster
    assert all(new[k][0] for k in range(3))
    assert new[0][1] == new[1][1] == sp.V2_NO_DIP          # measured, and marked: no dip between those two


def test_never_below_the_area_threshold_so_diffuse_cells_cannot_leak():
    # weak peak barely above the threshold in a bright diffuse cytoplasm
    a, m, pk, truth = scene([(24, 24, 3, 32)], cyto=35)
    comp, _ = ndi.label(a >= THR, np.ones((3, 3), bool))
    v2 = areas(am.progressive_v2, a, m, pk)[0]
    assert v2 <= int((comp == comp[24, 24]).sum())


def test_application_mode_same_count_new_sizes():
    a, m, pk, truth = scene([(14, 14, 3, 150), (14, 21, 3, 90), (32, 30, 2, 120)])
    s = sg_v4.Settings(prominence=3, threshold=THR, engine='Local multiscale', split=True, split_method=sg_v4.PROG2, pixel_um=.5)
    d = sg_v4.compute(a, m, .5, .5, s, 'x')
    assert sg_v4.selected_result(s) == 3 and len(d['results']) == 4
    assert d['results'][3][-1]['count'] == d['results'][0][-1]['count']
    gs = [g for g in d['results'][3][1] if g[6] != 'Below size threshold']
    assert len(gs) == 3 and all(g[5] is not None for g in gs)
    assert sg_v4.render(d, sg_v4.PROG2).size == (a.shape[1] * 2, a.shape[0] * 2)
    other = sg_v4.Settings(prominence=3, threshold=THR, engine='Local multiscale', split=True, split_method='Watershed', pixel_um=.5)
    assert len(sg_v4.compute(a, m, .5, .5, other, 'x')['results']) == 3   # computed only when selected
