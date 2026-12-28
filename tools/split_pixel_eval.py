"""Same physical granules imaged with different pixel sizes and blur (perfect detection: area method only).
    .venv\Scripts\python.exe tools\split_pixel_eval.py <repo folder>"""
import sys, math
from pathlib import Path
import numpy as np
from scipy import ndimage as ndi
ROOT = Path(sys.argv[1]); sys.path[:0] = [str(ROOT), str(ROOT / 'tools')]
import sg_area_methods as am


def field(pix, psf_um, seed, grid=6):
    rng = np.random.default_rng(seed)
    cell = int(round(64 * 0.48 / pix)); shape = (grid * cell, grid * cell)
    obj = np.zeros(shape); m = np.zeros(shape, np.int32); truth = []
    yy0, xx0 = np.ogrid[:shape[0], :shape[1]]
    for i in range(grid):
        for j in range(grid):
            lab = i * grid + j + 1; y0, x0 = i * cell, j * cell; b = int(3 * .48 / pix) + 1
            m[y0 + b:y0 + cell - b, x0 + b:x0 + cell - b] = lab
            cyto = rng.uniform(5, 25); obj[m == lab] = cyto
            n = rng.choice([1, 2, 3, 4], p=[.35, .3, .2, .15]); placed = []
            for _ in range(n):
                r_um = rng.uniform(0.48, 2.4); v = rng.uniform(50, 200); r = r_um / pix
                for _ in range(60):
                    if not placed:
                        cy, cx = y0 + cell / 2 + rng.uniform(-4, 4) * .48 / pix, x0 + cell / 2 + rng.uniform(-4, 4) * .48 / pix
                    else:
                        py, px_, pr = placed[rng.integers(len(placed))][:3]
                        ang = rng.uniform(0, 2 * math.pi); dist = pr + r + rng.uniform(-1.5, 2.0) * .48 / pix
                        cy, cx = py + dist * math.sin(ang), px_ + dist * math.cos(ang)
                    mg = 8 * .48 / pix
                    ok = (y0 + mg + r < cy < y0 + cell - mg - r) and (x0 + mg + r < cx < x0 + cell - mg - r)
                    ok &= all(math.hypot(cy - q[0], cx - q[1]) > 0.75 * (r + q[2]) for q in placed)
                    if ok:
                        break
                else:
                    continue
                cy, cx = int(round(cy)), int(round(cx))
                placed.append((cy, cx, r, v, (yy0 - cy) ** 2 + (xx0 - cx) ** 2 <= r * r))
            for cy, cx, r, v, d in placed:
                obj[d] = np.maximum(obj[d], cyto + v)
                truth.append(dict(y=cy, x=cx, r_um=r * pix, v=v, area_um2=float(d.sum()) * pix * pix))
    img = ndi.gaussian_filter(obj, psf_um / pix) + 12
    img = rng.poisson(np.clip(img, 0, None)) + rng.normal(0, 2.0, shape)
    return np.clip(np.rint(img), 0, 255).astype(np.uint8), m, truth


CASES = [('Actuel : pixel 0,48 µm, flou 0,48 µm', .48, .48),
         ('Pixel 0,24 µm, même objectif', .24, .48),
         ('Pixel 0,24 µm, meilleur objectif (flou 0,24)', .24, .24),
         ('Pixel 0,12 µm, objectif haut de gamme (flou 0,12)', .12, .12)]
for name, pix, psf in CASES:
    res = {'Watershed': [], 'Half-max': []}; v_all = []; r_all = []
    for seed in (1, 2):
        a, m, truth = field(pix, psf, seed)
        peaks = np.array([(t['y'], t['x']) for t in truth], int)
        out = {'Watershed': am.watershed_split(a, m, 45, peaks),
               'Half-max': am.half_max(a, m, 45, peaks, bg_radius=max(2, int(round(8 * .48 / pix))))}
        for k, t in enumerate(truth):
            v_all.append(t['v']); r_all.append(t['r_um'])
            for meth in res:
                ar = out[meth][k][0]
                res[meth].append(np.nan if ar is None else ar * pix * pix / t['area_um2'])
    v = np.array(v_all); rr = np.array(r_all)
    print('\n' + name)
    for meth, ratio in res.items():
        ratio = np.array(ratio); ok = ~np.isnan(ratio)
        bright = np.nanmedian(ratio[v >= np.quantile(v, 2 / 3)]); dim = np.nanmedian(ratio[v <= np.quantile(v, 1 / 3)])
        small = np.nanmedian(ratio[rr < 1.0]); large = np.nanmedian(ratio[rr > 1.8])
        print(f'   {meth:10s} measured {ok.mean():.2f} | median measured/true {np.nanmedian(ratio):.2f} | within ±25% {np.mean(np.abs(ratio[ok] - 1) <= .25):.2f}'
              f' | bright/dim {bright / dim:.2f} | small (<1 µm radius) {small:.2f} | large (>1.8 µm) {large:.2f}')
