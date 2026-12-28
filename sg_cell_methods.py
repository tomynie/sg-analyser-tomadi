"""EXPERIMENTAL cell segmentation guided by nuclei (not used by the application, nothing exported).

Classical "seeded watershed" (as CellProfiler: primary objects = nuclei, secondary objects = cells):
    1. nuclei: nucleus channel, flattened (top-hat removes the broad cytoplasm / uneven background),
       smoothed, Otsu threshold, holes filled, small debris removed, touching nuclei split on their shape
       (distance-transform watershed, h-maxima so that one round nucleus gives one seed);
    2. cell area: cytoplasm (G3BP1 channel + nucleus channel, smoothed) above a threshold, holes filled;
    3. cells: each nucleus grows into the cell area (watershed on the cytoplasm intensity gradient, slightly
       compact), until it meets a neighbour. Cell area not reached from any nucleus stays background.
Consequences by construction: one cell = one nucleus (no merged cells), no cell without a nucleus
(no split cells). A cell with two nuclei (mitosis, binucleated) becomes two cells: flagged by the
benchmark, not hidden. Pure CPU, no deep learning.
"""
import numpy as np
from scipy import ndimage as ndi
from skimage.filters import threshold_otsu, sobel
from skimage.morphology import h_maxima, disk
from skimage.segmentation import watershed

STRUCT = np.ones((3, 3), bool)


def flatten(img, radius):
    f = img.astype(np.float32)
    return f - ndi.grey_opening(f, footprint=disk(radius))


def drop_small(mask_or_lab, min_area):
    lab, _ = (ndi.label(mask_or_lab, STRUCT) if mask_or_lab.dtype == bool else (mask_or_lab, None))
    sizes = np.bincount(lab.ravel()); bad = np.nonzero(sizes < min_area)[0]
    out = np.where(np.isin(lab, bad), 0, lab)
    return out > 0 if mask_or_lab.dtype == bool else out


def cell_area(sig, min_area=300):
    """Cells vs background on the G3BP1 channel: Otsu threshold of log(1 + smoothed signal), so the
    threshold adapts to each image (EXAMPLE: background 1-3, cells 3-45 after smoothing)."""
    s = ndi.gaussian_filter(sig.astype(np.float32), 2.0)
    t = np.expm1(threshold_otsu(np.log1p(s)))
    fg = ndi.binary_fill_holes(ndi.binary_closing(s > t, STRUCT, iterations=2))
    return drop_small(fg, min_area), float(t)


def robust_z(img, inside):
    v = img[inside]; med = np.median(v); mad = np.median(np.abs(v - med)) * 1.4826 or 1.0
    return (img - med) / mad


def nucleus_evidence(nuc, sig, area, radius_px=12):
    """Two independent cues, each normalised inside the cell area: nuclei are bright on the nucleus
    channel (flattened) and dark on G3BP1 (cytoplasmic protein, excluded from the nucleus)."""
    n = ndi.gaussian_filter(flatten(nuc, int(2 * radius_px)), 2.0)
    g = ndi.gaussian_filter(sig.astype(np.float32), 3.0)
    return robust_z(n, area) - robust_z(g, area)


def nuclei(nuc, area, radius_px=12, h=2.0, min_solidity=0.85, min_inside=0.8, evidence=None):
    """Label image of nuclei, inside the cell area. Candidate = bright compact object of the flattened,
    smoothed nucleus channel (Otsu inside the cell area). Kept only if plausible: area between 0.3x and
    4x a disk of radius_px, solidity >= min_solidity (round / oval, not a noise filament), at least
    min_inside of it inside the cell area. Touching nuclei are split on their shape (h-maxima)."""
    from skimage.measure import regionprops
    f = ndi.gaussian_filter(flatten(nuc, int(2 * radius_px)), 2.0) if evidence is None else evidence
    t = threshold_otsu(f[area]) if area.any() else np.inf
    fg = ndi.binary_fill_holes(ndi.binary_opening(f > t, STRUCT, iterations=2))
    a0 = np.pi * radius_px ** 2
    fg = drop_small(fg, int(0.3 * a0))
    dist = ndi.gaussian_filter(ndi.distance_transform_edt(fg), 1.5)
    seeds, _ = ndi.label(h_maxima(dist, h) & fg, STRUCT)
    lab = watershed(-dist, seeds, mask=fg, connectivity=STRUCT)
    for r in regionprops(lab):
        inside = area[tuple(r.coords.T)].mean()
        if not (0.3 * a0 <= r.area <= 4 * a0) or r.solidity < min_solidity or inside < min_inside:
            lab[lab == r.label] = 0
    return relabel(lab)


def cells(sig, nuc, radius_px=12, compactness=0.001, return_nuclei=False, cue='both'):
    area, _ = cell_area(sig)
    nl = nuclei(nuc, area, radius_px, evidence=nucleus_evidence(nuc, sig, area, radius_px) if cue == 'both' else None)
    elev = sobel(ndi.gaussian_filter(sig.astype(np.float32), 2.0))
    lab = watershed(elev, nl, mask=area | (nl > 0), connectivity=STRUCT, compactness=compactness)
    lab = keep_seeded_part(lab, nl)
    return (lab, nl) if return_nuclei else lab


def keep_seeded_part(lab, nl):
    """Each cell keeps only its connected piece that contains its nucleus."""
    out = np.zeros_like(lab)
    for k, sl in enumerate(ndi.find_objects(lab), 1):
        if sl is None:
            continue
        piece, n = ndi.label(lab[sl] == k, STRUCT)
        if n > 1:
            keep = np.bincount(piece[(nl[sl] == k)].ravel(), minlength=n + 1); keep[0] = 0
            piece = piece == keep.argmax()
        else:
            piece = piece > 0
        out[sl][piece] = k
    return out


def relabel(lab):
    ids = np.unique(lab); ids = ids[ids > 0]
    lut = np.zeros(lab.max() + 1, np.int32); lut[ids] = np.arange(1, len(ids) + 1)
    return lut[lab]
