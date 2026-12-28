"""EXPERIMENTAL area methods (sg_area_methods.py, not used by the application).
The reference implementations must reproduce the application; the candidates must do what they claim."""
import numpy as np
import pytest
from scipy import ndimage as ndi
from conftest import EXAMPLE
import sg_v4
import sg_area_methods as am
from synthetic import disk


@pytest.mark.slow
@pytest.mark.parametrize('i', range(4))
def test_reference_methods_reproduce_the_application(i):
    s = sg_v4.Settings(engine='Legacy Python', prominence=30, threshold=45)
    p = sg_v4.scan(EXAMPLE)[0][i]
    a, m, sx, sy = sg_v4.load(p, s)
    d = sg_v4.compute(a, m, sx, sy, s, p.signal.name)
    peaks = np.array([(g[3], g[2]) for g in d['results'][0][1]], int).reshape(-1, 2)
    for mode, fn in enumerate((am.conservative, am.watershed_split, am.progressive)):
        app = {(g[3], g[2]): g[5] for g in d['results'][mode][1]}
        mine = fn(a, m, 45, peaks)
        for k, (y, x) in enumerate(peaks):
            expect = None if app[(y, x)] is None else round(app[(y, x)] / (sx * sy))
            assert mine[k][0] == expect, (fn.__name__, (y, x), mine[k], app[(y, x)])


def plateau(shape, parts):
    img = np.full(shape, 10.)
    for mask, v in parts:
        img[mask] = np.maximum(img[mask], v)
    return img


def test_hierarchical_progressive_resolves_what_progressive_cannot():
    """A (200) and B (190) joined at 150; C (100) joined to B at 80. No single level separates all
    three before C disappears (the original Progressive gives up); level by level it does."""
    sh = (40, 70); m = np.zeros(sh, np.int32); m[2:38, 2:68] = 1
    A, B, C = disk(sh, 20, 15, 5), disk(sh, 20, 31, 5), disk(sh, 20, 50, 5)
    ab = np.zeros(sh, bool); ab[19:22, 19:28] = True
    bc = np.zeros(sh, bool); bc[19:22, 35:47] = True
    img = plateau(sh, [(bc, 80), (C, 100), (ab, 150), (B, 190), (A, 200)])
    peaks = np.array([(20, 15), (20, 31), (20, 50)])
    img[20, 15] += 1; img[20, 31] += 1; img[20, 50] += 1
    a = img.astype(np.uint8)
    assert all(v[0] is None for v in am.progressive(a, m, 45, peaks).values())
    h = am.progressive_hierarchical(a, m, 45, peaks)
    assert all(v[0] for v in h.values())
    assert sum(v[0] for v in h.values()) == int((a >= 45).sum())          # the whole cluster is shared


def test_half_max_area_does_not_depend_on_brightness():
    """Same disk (r = 4 px), blurred, at two brightness levels: the threshold area changes a lot,
    the half-max area does not."""
    sh = (40, 80); m = np.zeros(sh, np.int32); m[2:38, 2:38] = 1; m[2:38, 42:78] = 2
    obj = np.full(sh, 15.); obj[disk(sh, 20, 20, 4)] = 15 + 220; obj[disk(sh, 20, 60, 4)] = 15 + 70
    a = np.clip(np.rint(ndi.gaussian_filter(obj, 1.0) + 10), 0, 255).astype(np.uint8)
    peaks = np.array([(20, 20), (20, 60)])
    ws = am.watershed_split(a, m, 45, peaks); hm = am.half_max(a, m, 45, peaks)
    true = int(disk(sh, 20, 20, 4).sum())
    assert ws[0][0] / ws[1][0] > 1.3                                     # threshold area: brightness-dependent
    assert abs(hm[0][0] / hm[1][0] - 1) < 0.15                           # half-max: not
    assert abs(hm[0][0] / true - 1) < 0.25 and abs(hm[1][0] / true - 1) < 0.25


def test_half_max_keeps_the_application_eligibility():
    sh = (30, 30); m = np.zeros(sh, np.int32); m[2:28, 2:28] = 1
    obj = np.full(sh, 15.); obj[disk(sh, 15, 15, 3)] = 40                # peak below the area threshold
    a = np.clip(np.rint(ndi.gaussian_filter(obj, 1.0)), 0, 255).astype(np.uint8)
    assert am.half_max(a, m, 45, np.array([(15, 15)]))[0] == (None, 'Below size threshold')


def test_half_max_clip_never_exceeds_the_threshold_area():
    """Diffuse case: a faint spot (peak ~54) on a G3BP1 shoulder just below the threshold (44), in a
    cytoplasm at 30. Plain half-max (level ~43) spreads into the shoulder; with floor='clip' the
    contour stays at the threshold (45): never larger than the threshold area, and the status says so."""
    sh = (40, 40); m = np.zeros(sh, np.int32); m[2:38, 2:38] = 1
    obj = np.full(sh, 30.); obj[disk(sh, 20, 20, 6)] = 44; obj[disk(sh, 20, 20, 2)] = 56
    a = np.clip(np.rint(ndi.gaussian_filter(obj, 1.0)), 0, 255).astype(np.uint8)
    lab = ndi.label(a >= 45, np.ones((3, 3), bool))[0]; thr_area = int((lab == lab[20, 20]).sum())
    peaks = np.array([(20, 20)])
    plain, clipped = am.half_max(a, m, 45, peaks)[0], am.half_max(a, m, 45, peaks, floor='clip')[0]
    assert plain[0] > thr_area                                           # the artefact
    assert clipped == (thr_area, 'Half-max limited by area threshold')   # the guard


def test_half_max_clip_leaves_bright_granules_unchanged():
    sh = (40, 40); m = np.zeros(sh, np.int32); m[2:38, 2:38] = 1
    obj = np.full(sh, 15.); obj[disk(sh, 20, 20, 4)] = 220
    a = np.clip(np.rint(ndi.gaussian_filter(obj, 1.0) + 10), 0, 255).astype(np.uint8)
    peaks = np.array([(20, 20)]); info = {}; regions = np.zeros(sh, np.int32)
    assert am.half_max(a, m, 45, peaks, floor='clip', info=info, regions=regions) == am.half_max(a, m, 45, peaks)
    assert info[0]['level'] > 45 and (regions == 1).sum() == am.half_max(a, m, 45, peaks)[0][0]


def test_half_max_stays_in_its_cell():
    sh = (30, 40); m = np.zeros(sh, np.int32); m[2:28, 2:20] = 1; m[2:28, 20:38] = 2
    obj = np.full(sh, 15.); obj[disk(sh, 15, 19, 4)] = 220                  # granule straddles the border
    a = np.clip(np.rint(ndi.gaussian_filter(obj, 1.0)), 0, 255).astype(np.uint8)
    assert am.half_max(a, m, 45, np.array([(15, 18)]), floor='clip')[0] == (None, 'Crosses cell boundary')
