"""EXPERIMENTAL granule-area methods. Only half_max(floor='clip') is used by the application, through the
opt-in V8 option Settings.half_max (sg_halfmax.py, docs/HALF_MAX_DEFINITION.md); the others are research only.

Every function takes the 8-bit signal, the Cellpose cell labels, the area threshold and the
detected peaks (N x 2, y/x), and returns one area in pixels per peak (None = not measured)
plus a status. They exist to be compared on images with known truth (tools/split_benchmark.py)
before any of them is proposed for the application.

Reference methods (reproduce sg_v4.compute with default shape filters; checked identical on EXAMPLE):
    conservative, watershed_split, progressive
Candidates:
    progressive_hierarchical  the user's Progressive split, but each sub-cluster is separated at its
                              own level (the original needs one level that separates all peaks at once)
    half_max                  each granule's own contour at half of its height above the local
                              level (median around it), inside its watershed basin: does not depend
                              on brightness. Diffuse cytoplasm is its weak point (see the proposal)
    gaussian_fit              joint fit of one Gaussian per granule in each cluster; the known blur
                              (PSF) is removed from the fitted width: does not depend on brightness
                              and corrects the blur, but needs the PSF width
"""
import math
import numpy as np
from scipy import ndimage as ndi
from scipy.optimize import least_squares
from skimage.segmentation import watershed

STRUCT = np.ones((3, 3), bool)


def components(sig, m, thr):
    comp, n = ndi.label(sig >= thr, STRUCT)
    lo = np.full(n + 1, np.iinfo(np.int32).max, np.int32); hi = np.zeros(n + 1, np.int32)
    np.minimum.at(lo, comp.ravel(), m.ravel()); np.maximum.at(hi, comp.ravel(), m.ravel())
    edge = set(np.r_[comp[0], comp[-1], comp[:, 0], comp[:, -1]].tolist())
    return comp, n, lo, hi, edge


def _groups(sig, m, thr, peaks):
    comp, n, lo, hi, edge = components(sig, m, thr)
    by = {}
    for k, (y, x) in enumerate(peaks):
        by.setdefault(int(comp[y, x]), []).append(k)
    status = {}
    valid = {}
    for j, ks in by.items():
        if j == 0:
            why = 'Below size threshold'
        elif lo[j] != hi[j] or lo[j] == 0:
            why = 'Component crosses cell boundary'
        elif j in edge:
            why = 'Component touches image edge'
        else:
            valid[j] = ks; continue
        for k in ks:
            status[k] = why
    return comp, valid, status


def conservative(sig, m, thr, peaks):
    comp, valid, status = _groups(sig, m, thr, peaks)
    areas = np.bincount(comp.ravel())
    out = {k: (None, s) for k, s in status.items()}
    for j, ks in valid.items():
        for k in ks:
            out[k] = (int(areas[j]), 'Measured') if len(ks) == 1 else (None, 'Multiple maxima in component')
    return out


def _single_or(fn):
    """Single-peak components are measured as in Conservative; fn splits multi-peak ones."""
    def run(sig, m, thr, peaks, **kw):
        comp, valid, status = _groups(sig, m, thr, peaks)
        areas = np.bincount(comp.ravel())
        out = {k: (None, s) for k, s in status.items()}
        slices = ndi.find_objects(comp)
        for j, ks in valid.items():
            if len(ks) == 1:
                out[ks[0]] = (int(areas[j]), 'Measured'); continue
            sl = slices[j - 1]; region = comp[sl] == j
            local = [(int(peaks[k][0]) - sl[0].start, int(peaks[k][1]) - sl[1].start) for k in ks]
            labels, why = fn(sig[sl].astype(np.float32), region, local, thr, **kw)
            if labels is None:
                for k in ks:
                    out[k] = (None, why)
            else:
                for i, k in enumerate(ks, 1):
                    out[k] = (int(np.count_nonzero(labels == i)), why)
        return out
    return run


def _ws(signal, region, local, thr):
    marker = np.zeros(region.shape, np.int32)
    for i, (y, x) in enumerate(local, 1):
        marker[y, x] = i
    return watershed(-signal, marker, mask=region, connectivity=STRUCT), 'Estimated watershed area'


def _prog(signal, region, local, thr):
    import sg_progressive
    labels, level, sizes, why = sg_progressive.split_component(signal, region, local, thr)
    return labels, (why if labels is None else 'Estimated progressive area')


def _hier_cores(signal, region, local, level):
    """Recursively raise the level inside one group until every peak has its own core.
    Returns {peak index: core mask} or None for peaks that are never separated (no dip)."""
    out = {}
    stack = [(list(range(len(local))), level, region)]
    while stack:
        idx, lev, reg = stack.pop()
        if len(idx) == 1:
            out[idx[0]] = reg; continue
        yy = np.array([local[i][0] for i in idx]); xx = np.array([local[i][1] for i in idx])
        top = float(signal[yy, xx].min())
        done = False
        for L in np.arange(lev + 1, top + 1e-6, 1.0):
            core, n = ndi.label(reg & (signal >= L), STRUCT)
            ids = core[yy, xx]
            if np.any(ids == 0):
                break                                   # weakest peak vanished before separating
            if len(set(ids.tolist())) > 1:
                for c in set(ids.tolist()):
                    sub = [i for i, v in zip(idx, ids) if v == c]
                    stack.append((sub, L, core == c))
                done = True
                break
        if not done:
            for i in idx:
                out[i] = None                           # these peaks share one hill: no dip between them
    return out


def _hier(signal, region, local, thr):
    cores = _hier_cores(signal, region, local, float(thr))
    if any(v is None for v in cores.values()):
        return None, 'Peaks without an intensity dip between them'
    marker = np.zeros(region.shape, np.int32)
    for i, c in cores.items():
        marker[c] = i + 1
    labels = watershed(-signal, marker, mask=region, connectivity=STRUCT)
    return labels, 'Estimated hierarchical progressive area'


watershed_split = _single_or(_ws)
progressive = _single_or(_prog)
progressive_hierarchical = _single_or(_hier)


def _cell_background(sig, m, thr):
    """Per cell: median of its pixels below the area threshold (diffuse cytoplasmic level)."""
    bg = {}
    lab = m.ravel(); v = sig.ravel().astype(float); below = v < thr
    order = np.argsort(lab[below], kind='stable')
    lb, vb = lab[below][order], v[below][order]
    cells, starts = np.unique(lb, return_index=True)
    for c, a, b in zip(cells, starts, list(starts[1:]) + [len(lb)]):
        bg[int(c)] = float(np.median(vb[a:b]))
    return bg


def _peak_height(sm, y, x):
    return float(sm[max(0, y - 1):y + 2, max(0, x - 1):x + 2].max())


def local_background(sig, radius):
    """Morphological background (grey opening with a disk, as the app's 'Background corrected' view), lightly smoothed."""
    yy, xx = np.ogrid[-radius:radius + 1, -radius:radius + 1]
    return ndi.gaussian_filter(ndi.grey_opening(sig.astype(np.float32), footprint=xx * xx + yy * yy <= radius * radius), 2.0)


def median_background(sig, m, radius):
    """Local level around each pixel: median over a (2r+1)^2 window (all pixels, cell borders ignored)."""
    f = sig.astype(np.float32)
    return ndi.median_filter(f, size=2 * radius + 1)


def half_max(sig, m, thr, peaks, fraction=0.5, max_open=None, bg_radius=8, bg_mode='median', min_peak='threshold', min_contrast=None, floor=None, regions=None, info=None):
    """Granule k = pixels of its watershed basin at or above b + fraction * (peak - b), connected to the
    peak and inside its own cell. Peak height from a lightly smoothed image (3x3 max).
    Benchmarked version (docs/P1_AREA_EXPERIMENT.md): b = local median over a 17 x 17 window (bg_radius=8),
    peak pixel at or above the area threshold (same eligibility as the application).
    floor='clip' (application option, docs/HALF_MAX_DEFINITION.md): the contour level is never below the
    area threshold, so a granule is never larger than at the threshold (diffuse cytoplasm cannot leak in);
    such granules get the status 'Half-max limited by area threshold'.
    regions: optional int array filled with k (1-based peak index) on each measured granule;
    info: optional dict filled with background, peak height and contour level per measured granule.
    Variants kept for the record: bg_radius=None (cell background, fails on diffuse cytoplasm),
    bg_mode='opening', max_open (closed-contour check), min_contrast (rejects low-contrast peaks),
    floor='reject' (no area when the half maximum is below the threshold: drops 60 % on EXAMPLE)."""
    info = {} if info is None else info
    if min_peak == 'threshold':
        min_peak = thr
    sm = ndi.gaussian_filter(sig.astype(np.float32), 0.7)
    bg = _cell_background(sig, m, thr)
    local = (median_background(sig, m, bg_radius) if bg_mode == 'median' else local_background(sig, bg_radius)) if bg_radius else None
    marker = np.zeros(sig.shape, np.int32)
    for k, (y, x) in enumerate(peaks, 1):
        marker[y, x] = k
    basins = watershed(-sm, marker, mask=m > 0, connectivity=STRUCT)
    out = {}
    edge = np.zeros(sig.shape, bool); edge[[0, -1], :] = True; edge[:, [0, -1]] = True
    for k, (y, x) in enumerate(peaks, 1):
        cell = int(m[y, x])
        if cell == 0:
            out[k - 1] = (None, 'Outside cells'); continue
        b = float(local[y, x]) if local is not None else bg.get(cell, 0.); h = _peak_height(sm, y, x)
        if min_peak is not None and sig[y, x] < min_peak:
            out[k - 1] = (None, 'Below size threshold'); continue
        if h - b < 4:
            out[k - 1] = (None, 'Peak not above background'); continue
        if min_contrast is not None and h - b < min_contrast:
            out[k - 1] = (None, 'Contrast too low to delimit'); continue
        level = b + fraction * (h - b)
        limited = False
        if floor == 'reject' and level < thr:
            out[k - 1] = (None, 'Half maximum below area threshold'); continue
        if floor == 'clip' and level < thr:
            level, limited = float(thr), True               # never extend below the area threshold
        # Limited granules follow the application's own rule: raw pixels at or above the threshold.
        lab, _ = ndi.label((basins == k) & ((sig >= thr) if limited else (sm >= level) & ((sig >= thr) if floor == 'clip' else True)), STRUCT)
        reg = lab == lab[y, x] if lab[y, x] else None
        if reg is None:
            out[k - 1] = (None, 'Peak below its own half maximum'); continue
        if (reg & edge).any():
            out[k - 1] = (None, 'Touches image edge'); continue
        if (m[reg] != cell).any():
            out[k - 1] = (None, 'Crosses cell boundary'); continue
        if max_open is not None:
            # Closed contour check: share of the ring around the region that is NOT this granule's own
            # basin in its own cell (i.e. the region runs into a neighbour's basin or out of the cell).
            ring = ndi.binary_dilation(reg, STRUCT) & ~reg
            open_ = float(np.mean((basins[ring] != k) | (m[ring] != cell))) if ring.any() else 1.
            if open_ > max_open:
                out[k - 1] = (None, 'Not delimited at half maximum (open contour)'); continue
        out[k - 1] = (int(reg.sum()), 'Half-max limited by area threshold' if limited else 'Estimated half-max area')
        info[k - 1] = dict(background=b, peak=h, level=level)
        if regions is not None:
            regions[reg] = k
    return out


def gaussian_fit(sig, m, thr, peaks, psf_sigma=1.0, pad=3):
    """One Gaussian per granule, fitted jointly per cluster (component at the area threshold, padded),
    background fixed to the cell background. Object radius r from the second moment:
    sigma_fit^2 = r^2/4 + psf^2  ->  area = pi r^2 (disk-equivalent, in pixels)."""
    comp, valid, status = _groups(sig, m, thr, peaks)
    bg = _cell_background(sig, m, thr)
    out = {k: (None, s) for k, s in status.items()}
    slices = ndi.find_objects(comp)
    f = sig.astype(float)
    for j, ks in valid.items():
        sl = slices[j - 1]
        y0, y1 = max(0, sl[0].start - pad), min(sig.shape[0], sl[0].stop + pad)
        x0, x1 = max(0, sl[1].start - pad), min(sig.shape[1], sl[1].stop + pad)
        cell = int(m[peaks[ks[0]][0], peaks[ks[0]][1]])
        win = (slice(y0, y1), slice(x0, x1))
        use = ndi.binary_dilation(comp[win] == j, STRUCT, iterations=pad) & (m[win] == cell)
        yy, xx = np.nonzero(use); z = f[win][use] - bg.get(cell, 0.)
        p0 = []
        for k in ks:
            py, px = peaks[k]
            p0 += [max(f[py, px] - bg.get(cell, 0.), 1.), py - y0, px - x0, 1.5]
        lo = []; hi = []
        for k in ks:
            py, px = peaks[k]
            lo += [0., py - y0 - 2, px - x0 - 2, 0.3]; hi += [400., py - y0 + 2, px - x0 + 2, 12.]
        def model(p):
            out_ = np.zeros(len(z))
            for i in range(len(ks)):
                A, cy, cx, s = p[4 * i:4 * i + 4]
                out_ += A * np.exp(-((yy - cy) ** 2 + (xx - cx) ** 2) / (2 * s * s))
            return out_
        try:
            r = least_squares(lambda p: model(p) - z, p0, bounds=(lo, hi), method='trf', max_nfev=400)
        except Exception as e:                           # pragma: no cover
            for k in ks:
                out[k] = (None, f'Fit failed: {e}')
            continue
        for i, k in enumerate(ks):
            s = r.x[4 * i + 3]
            r2 = 4 * max(s * s - psf_sigma ** 2, 0.)
            out[k] = (math.pi * r2, 'Estimated Gaussian-fit area (PSF removed)')
    return out


def progressive_v2(sig, m, thr, peaks):
    """V10.3 application method (sg_progressive.own_level_component), every valid component, single peaks included."""
    import sg_progressive
    comp, valid, status = _groups(sig, m, thr, peaks)
    base = sg_progressive.cell_levels(sig, m, thr)
    out = {k: (None, s) for k, s in status.items()}
    slices = ndi.find_objects(comp)
    for j, ks in valid.items():
        sl = slices[j - 1]; region = comp[sl] == j
        local = [(int(peaks[k][0]) - sl[0].start, int(peaks[k][1]) - sl[1].start) for k in ks]
        labels, st = sg_progressive.own_level_component(sig[sl], region, local, thr, base.get(int(m[sl][region][0]), 0.))
        for i, k in enumerate(ks, 1):
            out[k] = (int(np.count_nonzero(labels == i)), st[i - 1])
    return out


METHODS = {'Conservative': conservative, 'Watershed': watershed_split, 'Progressive': progressive, 'Progressive V2': progressive_v2,
           'Progressive hierarchical': progressive_hierarchical, 'Half-max': half_max, 'Gaussian fit': gaussian_fit}
