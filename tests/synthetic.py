"""Synthetic fields with known ground truth.

Two families:

* ``disk_field``: exact, noise-free geometry for logic tests. Each granule is
  a flat disk at ``value`` with a single brightest centre pixel
  (``value + peak``), so the thresholded component and the unique maximum are
  known exactly. Optional ``bridges`` join granules with a 1-pixel-wide line
  just above the area threshold to build multi-peak clusters whose correct
  partition is known up to the bridge pixels.
* ``gaussian_field``: realistic spots (Gaussian PSF, background, Poisson-like
  and Gaussian noise, fixed seed) for the later quantitative comparison of
  detection and separation methods (P1). The true granule is the disk that
  generated the spot before blurring; ``truth`` keeps its pixel area.

Everything is deterministic (fixed seed). Returned images are uint8, masks int32.
"""
from dataclasses import dataclass, field
import numpy as np
from scipy import ndimage as ndi


@dataclass
class Granule:
    y: int
    x: int
    r: float
    value: int = 200        # plateau intensity
    peak: int = 1           # centre pixel = value + peak (unique maximum)


@dataclass
class Field:
    a: np.ndarray           # uint8 signal
    m: np.ndarray           # int32 cell labels (0 = background)
    truth: list = field(default_factory=list)   # one dict per granule


def disk(shape, y, x, r):
    yy, xx = np.ogrid[:shape[0], :shape[1]]
    return (yy - y) ** 2 + (xx - x) ** 2 <= r * r


def line(shape, p, q):
    """Rasterized straight segment between two (y, x) points, 4-connected free."""
    n = int(max(abs(q[0] - p[0]), abs(q[1] - p[1]))) + 1
    out = np.zeros(shape, bool)
    yy = np.rint(np.linspace(p[0], q[0], n)).astype(int)
    xx = np.rint(np.linspace(p[1], q[1], n)).astype(int)
    out[yy, xx] = True
    return out


def disk_field(shape=(64, 64), background=10, cells=(), granules=(), bridges=()):
    """cells: iterable of (label, (y0, y1, x0, x1)) rectangles.
    granules: iterable of Granule. bridges: iterable of (i, j, value) joining
    granule i and j centres with a line at ``value`` (drawn under the disks)."""
    a = np.full(shape, background, np.int32)
    m = np.zeros(shape, np.int32)
    for label, (y0, y1, x0, x1) in cells:
        m[y0:y1, x0:x1] = label
    granules = list(granules)
    for i, j, value in bridges:
        gi, gj = granules[i], granules[j]
        a[line(shape, (gi.y, gi.x), (gj.y, gj.x))] = value
    truth = []
    for g in granules:
        d = disk(shape, g.y, g.x, g.r)
        a[d] = g.value
        a[g.y, g.x] = g.value + g.peak
        truth.append({'center': (g.y, g.x), 'pixels': int(d.sum()), 'cell': int(m[g.y, g.x])})
    if a.max() > 255 or a.min() < 0:
        raise ValueError('Synthetic intensities must fit in 8 bits')
    return Field(a.astype(np.uint8), m, truth)


def gaussian_field(shape=(128, 128), cells=(), granules=(), background=12, psf_sigma=1.2,
                   gain=1.0, read_noise=2.0, seed=0):
    """Realistic spots: disks blurred by a Gaussian PSF, plus noise.
    ``truth[i]['pixels']`` is the generating disk area (not what a threshold sees)."""
    rng = np.random.default_rng(seed)
    obj = np.zeros(shape, float)
    m = np.zeros(shape, np.int32)
    for label, (y0, y1, x0, x1) in cells:
        m[y0:y1, x0:x1] = label
    truth = []
    for g in granules:
        d = disk(shape, g.y, g.x, g.r)
        obj[d] = np.maximum(obj[d], g.value)
        truth.append({'center': (g.y, g.x), 'pixels': int(d.sum()), 'cell': int(m[g.y, g.x]), 'value': g.value})
    img = ndi.gaussian_filter(obj, psf_sigma) + background
    img = rng.poisson(np.clip(img * gain, 0, None)) / gain + rng.normal(0, read_noise, shape)
    return Field(np.clip(np.rint(img), 0, 255).astype(np.uint8), m, truth)
