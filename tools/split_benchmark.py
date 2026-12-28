"""Known-truth benchmark of granule-area methods (sg_area_methods.py). Read-only: changes nothing in the app.

    .venv\\Scripts\\python.exe tools\\split_benchmark.py [--fiji]      (writes docs/benchmarks/split_benchmark.json)

Synthetic cells (diffuse cytoplasmic G3BP1 level) contain clusters of 1-4 granules (disks of radius
1-5 px, i.e. 0.5-2.4 um at 0.48 um/px, brightness 50-200 above the cytoplasm), touching, separated or
overlapping, blurred by a Gaussian PSF (sigma 0.7, 1.0 or 1.5 px), with Poisson and read noise.
The true area of a granule is the area of its disk.

Peaks are given in two ways, to separate the area method from the detection:
  oracle  the true centres (what each method does when detection is perfect)
  fiji    the application's detection (Fiji native, prominence 30), only with --fiji
"""
from pathlib import Path
import argparse, json, math, sys
import numpy as np
from scipy import ndimage as ndi

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]
import sg_area_methods as am  # noqa: E402

PIX = 0.4815
THR = 45
CELL = 64


def disk(shape, y, x, r):
    yy, xx = np.ogrid[:shape[0], :shape[1]]
    return (yy - y) ** 2 + (xx - x) ** 2 <= r * r


def field(psf, seed, grid=8, profile='flat'):
    rng = np.random.default_rng(seed)
    shape = (grid * CELL, grid * CELL)
    obj = np.zeros(shape); m = np.zeros(shape, np.int32); truth = []
    for i in range(grid):
        for j in range(grid):
            lab = i * grid + j + 1; y0, x0 = i * CELL, j * CELL
            m[y0 + 3:y0 + CELL - 3, x0 + 3:x0 + CELL - 3] = lab
            cyto = rng.uniform(5, 25); obj[m == lab] = cyto              # diffuse cytoplasm above background
            n = rng.choice([1, 2, 3, 4], p=[.35, .3, .2, .15])
            placed = []
            for t in range(n):
                r = rng.uniform(1.0, 5.0); v = rng.uniform(50, 200)
                for _ in range(60):
                    if not placed:
                        cy, cx = y0 + CELL / 2 + rng.uniform(-4, 4), x0 + CELL / 2 + rng.uniform(-4, 4)
                    else:
                        py, px, pr = placed[rng.integers(len(placed))][:3]
                        ang = rng.uniform(0, 2 * math.pi); dist = pr + r + rng.uniform(-1.5, 2.0)
                        cy, cx = py + dist * math.sin(ang), px + dist * math.cos(ang)
                    ok = (y0 + 8 + r < cy < y0 + CELL - 8 - r) and (x0 + 8 + r < cx < x0 + CELL - 8 - r)
                    ok &= all(math.hypot(cy - q[0], cx - q[1]) > 0.75 * (r + q[2]) for q in placed)
                    if ok:
                        break
                else:
                    continue
                cy, cx = int(round(cy)), int(round(cx))
                placed.append((cy, cx, r, v, disk(shape, cy, cx, r)))
            for cy, cx, r, v, d in placed:
                truth.append(dict(cell=lab, y=cy, x=cx, r=r, v=v, px=int(d.sum()), cluster=len(placed)))
            for cy, cx, r, v, d in placed:
                if profile == 'sphere':                                  # projected sphere: brightest at the centre
                    yy, xx = np.nonzero(d); rho2 = ((yy - cy) ** 2 + (xx - cx) ** 2) / (r * r)
                    obj[yy, xx] = np.maximum(obj[yy, xx], cyto + v * np.sqrt(np.clip(1 - rho2, 0, 1)))
                else:
                    obj[d] = np.maximum(obj[d], cyto + v)                # overlap: the brighter granule wins
    img = ndi.gaussian_filter(obj, psf) + 12
    img = rng.poisson(np.clip(img, 0, None)) + rng.normal(0, 2.0, shape)
    return np.clip(np.rint(img), 0, 255).astype(np.uint8), m, truth


def fiji_peaks(a, fiji_dir):
    import sg_v4, sg_detection as det
    s = sg_v4.Settings(engine='Fiji native', prominence=30, threshold=THR, fiji_dir=fiji_dir)
    corrected, response = det.signals(a, s)
    return np.asarray(det.detect(a, s, corrected, response), int).reshape(-1, 2)


def match(peaks, truth, shape):
    """detected peak -> true granule whose disk contains it (else nearest centre within r + 1.5 px)."""
    owner = {}
    for k, (y, x) in enumerate(peaks):
        best = None
        for i, t in enumerate(truth):
            dd = math.hypot(y - t['y'], x - t['x'])
            if dd <= t['r'] + 1.5 and (best is None or dd < best[0]):
                best = (dd, i)
        if best is not None:
            owner.setdefault(best[1], k)                 # first (closest-listed) peak per granule
    return owner


def evaluate(psf, peaks_mode, fiji_dir=None, seeds=(1, 2, 3, 4), psf_assumed=None, profile='flat'):
    rows = []; extra = dict(missed=0, false_or_duplicate=0, granules=0)
    for seed in seeds:
        a, m, truth = field(psf, seed + int(psf * 100), profile=profile)
        if peaks_mode == 'oracle':
            peaks = np.array([(t['y'], t['x']) for t in truth], int); owner = {i: i for i in range(len(truth))}
        else:
            peaks = fiji_peaks(a, fiji_dir); owner = match(peaks, truth, a.shape)
            extra['false_or_duplicate'] += len(peaks) - len(owner)
        extra['missed'] += len(truth) - len(owner); extra['granules'] += len(truth)
        res = {}
        for name, fn in am.METHODS.items():
            kw = {'psf_sigma': psf_assumed or psf} if name == 'Gaussian fit' else {}
            res[name] = fn(a, m, THR, peaks, **kw)
        for i, t in enumerate(truth):
            row = dict(t, detected=i in owner)
            for name in am.METHODS:
                row[name] = res[name][owner[i]][0] if i in owner else None
            rows.append(row)
    return rows, extra


def summarize(rows):
    out = {}
    v = np.array([r['v'] for r in rows]); rad = np.array([r['r'] for r in rows])
    bright, dim = v >= np.quantile(v, 2 / 3), v <= np.quantile(v, 1 / 3)
    small, large = rad < 2.2, rad > 3.8
    for name in am.METHODS:
        got = np.array([np.nan if r[name] is None else r[name] for r in rows], float)
        true = np.array([r['px'] for r in rows], float)
        ok = ~np.isnan(got) & np.array([r['detected'] for r in rows])
        ratio = got / true
        med = lambda sel: float(np.nanmedian(ratio[sel & ok])) if (sel & ok).any() else float('nan')
        cells = {}
        for r, g in zip(rows, got):
            c = cells.setdefault((r['cell'], id(rows)), [0., 0., True]); c[0] += r['px']
            if np.isnan(g):
                c[2] = False
            else:
                c[1] += g
        tot = [c[1] / c[0] for c in cells.values() if c[2]]
        out[name] = dict(
            measured=float(ok.sum() / max(1, sum(r['detected'] for r in rows))),
            median_ratio=med(np.ones(len(rows), bool)),
            within_25pct=float(np.mean(np.abs(ratio[ok] - 1) <= .25)) if ok.any() else float('nan'),
            bright_over_dim=med(bright) / med(dim),
            small_ratio=med(small), large_ratio=med(large),
            in_clusters_ratio=med(np.array([r['cluster'] > 1 for r in rows])),
            measured_in_clusters=float(np.mean([not np.isnan(g) for g, r in zip(got, rows) if r['cluster'] > 1 and r['detected']])),
            cell_total_ratio=float(np.median(tot)) if tot else float('nan'),
            cells_fully_measured=float(len(tot) / len(cells)))
    return out


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--fiji', action='store_true'); args = ap.parse_args()
    fiji_dir = None
    if args.fiji:
        fiji_dir = json.loads((Path.home() / '.sg_tomhadi_v4.json').read_text())['fiji_dir']
    report = {}
    for psf in (0.7, 1.0, 1.5):
        for mode in (['oracle', 'fiji'] if args.fiji else ['oracle']):
            rows, extra = evaluate(psf, mode, fiji_dir)
            report[f'psf {psf} / {mode}'] = dict(extra=extra, methods=summarize(rows))
        rows, _ = evaluate(psf, 'oracle', psf_assumed=psf * 1.3)
        report[f'psf {psf} / oracle / Gaussian fit with PSF overestimated by 30%'] = summarize(rows)['Gaussian fit']
    for mode in (['oracle', 'fiji'] if args.fiji else ['oracle']):            # second granule shape
        rows, extra = evaluate(1.0, mode, fiji_dir, profile='sphere')
        report[f'SPHERES psf 1.0 / {mode}'] = dict(extra=extra, methods=summarize(rows))
    out = ROOT / 'docs' / 'benchmarks' / 'split_benchmark.json'
    out.parent.mkdir(exist_ok=True)
    out.write_bytes((json.dumps(report, indent=1) + '\n').encode('utf-8'))
    for key, val in report.items():
        print('\n==', key)
        if 'methods' in val:
            e = val['extra']; print(f"   granules {e['granules']}, missed by detection {e['missed']}, extra peaks {e['false_or_duplicate']}")
            print(f"   {'method':26s} meas.  med.ratio  ±25%  bright/dim  small  large  clusters(meas.)  cell total (cells)")
            for n, s in val['methods'].items():
                print(f"   {n:26s} {s['measured']:.2f}  {s['median_ratio']:6.2f}   {s['within_25pct']:.2f}  {s['bright_over_dim']:6.2f}   {s['small_ratio']:5.2f}  {s['large_ratio']:5.2f}  "
                      f"{s['in_clusters_ratio']:5.2f} ({s['measured_in_clusters']:.2f})   {s['cell_total_ratio']:5.2f} ({s['cells_fully_measured']:.2f})")
        else:
            print('   ', {k: round(v, 2) for k, v in val.items()})


if __name__ == '__main__':
    main()
