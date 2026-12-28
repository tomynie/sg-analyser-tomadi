"""EXPERIMENTAL, read-only: does the measured granule area follow brightness on REAL images (EXAMPLE)?

No hand-traced truth is needed: we change only the brightness of each image, never the size of anything,
so a reliable size measure must give the same area. Same granules (counted on the original image) are
measured on brightened / dimmed copies with the threshold rule (Watershed) and with Half-max (clip).

Two scenarios:
  granules : only what sticks out of the local level changes (more G3BP1 in granules, same cytoplasm):
             new = level + f * (signal - level), level = median 17x17;
  exposure : the whole image is multiplied by f (longer exposure / brighter staining).
Pixels are rounded and clipped to 0-255 as in a real 8-bit image.

    .venv\\Scripts\\python.exe tools\\halfmax_brightness_test.py
"""
import sys
from pathlib import Path
import numpy as np
ROOT = Path(__file__).resolve().parents[1]; sys.path[:0] = [str(ROOT)]
import sg_v4, sg_area_methods as am
from sg_halfmax import FULL

FACTORS = (0.75, 1.5)
s = sg_v4.Settings(engine='Legacy Python', prominence=30, threshold=45)


def areas(sig, m, peaks):
    ws = am.watershed_split(sig, m, s.threshold, peaks)
    hm = am.half_max(sig, m, s.threshold, peaks, floor='clip')
    return ws, hm


def ratio(ref, new, keep):
    r = [new[k][0] / ref[k][0] for k in keep if ref[k][0] and new[k][0]]
    return np.mean(r) if r else np.nan, len(r)   # mean of per-granule ratios (a median hid the clipped granules)


for p in sg_v4.scan(ROOT / 'EXAMPLE')[0]:
    a, m, sx, sy = sg_v4.load(p, s)
    d = sg_v4.compute(a, m, sx, sy, s, p.signal.name)
    g = d['results'][0][1]
    peaks = np.array([(r[3], r[2]) for r in g], int).reshape(-1, 2)
    ws0, hm0 = areas(a, m, peaks)
    full = [k for k in range(len(peaks)) if hm0[k][1] == FULL]
    level = am.median_background(a, m, 8)
    print(f'\n{p.signal.name}: {len(peaks)} granules, {len(full)} with a full half-max')
    for scen in ('granules', 'exposure'):
        for f in FACTORS:
            x = level + f * (a - level) if scen == 'granules' else a.astype(np.float32) * f
            x = np.clip(np.rint(x), 0, 255).astype(np.uint8)
            ws, hm = areas(x, m, peaks)
            allk = range(len(peaks))
            (rw, nw), (rh, nh), (rf, nf) = ratio(ws0, ws, allk), ratio(hm0, hm, allk), ratio(hm0, hm, full)
            print(f'  {scen:8s} x{f:<4}  area ratio (1 = reliable)  Watershed {rw:4.2f} (n={nw:4d})  '
                  f'Half-max all {rh:4.2f} (n={nh:4d})  Half-max full only {rf:4.2f} (n={nf:4d})  '
                  f'saturated px {np.mean(x == 255):.1%}')
