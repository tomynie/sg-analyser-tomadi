"""Generate the V7 reference baseline on EXAMPLE (no Fiji needed).

Usage (from the project folder):
    .venv\\Scripts\\python.exe tools\\make_baseline.py baseline\\v7_example_baseline.json --fiji C:\\path\\to\\Fiji

Records, for each engine/mode tested: per-image raw/counted peaks, audit
counts, measured/estimated areas for the three separation modes, plus SHA256
digests of the exact cell rows and granule rows. Any later change that alters
a single coordinate, status or area will change a digest.
Fiji native is included only when --fiji is given.
"""
from pathlib import Path
import sys, json, hashlib, platform, importlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import sg_v4  # noqa: E402


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=float).encode()).hexdigest()


def run(settings):
    pairs, log = sg_v4.scan(ROOT / 'EXAMPLE')
    images = {}
    for p in pairs:
        name = p.signal.relative_to(ROOT / 'EXAMPLE').as_posix()
        a, m, sx, sy = sg_v4.load(p, settings)
        d = sg_v4.compute(a, m, sx, sy, settings, name, {})
        modes = {}
        for label, (rows, gs, _meas, _est, info) in zip(('Conservative', 'Watershed', 'Progressive split'), d['results']):
            modes[label] = {
                'info': {k: v for k, v in info.items()},
                'total_area_um2': round(sum(g[5] for g in gs if g[5] is not None), 6),
                'cell_rows_sha256': digest(rows),
                'granule_rows_sha256': digest(gs),
            }
        images[name] = {
            'shape': list(a.shape), 'pixel_um': [sx, sy],
            'signal_sha256': hashlib.sha256(a.tobytes()).hexdigest(),
            'mask_sha256': hashlib.sha256(m.tobytes()).hexdigest(),
            'raw_peaks': len(d['raw_peaks']),
            'raw_peaks_sha256': digest(sorted(map(tuple, d['raw_peaks'].tolist()))),
            'audit_counts': d['audit_counts'],
            'progressive_details_sha256': digest(d['cluster_details']),
            'modes': modes,
        }
    totals = {}
    for label in ('Conservative', 'Watershed', 'Progressive split'):
        totals[label] = {k: sum(img['modes'][label]['info'][k] for img in images.values())
                         for k in ('cells', 'count', 'measured', 'estimated', 'unmeasured')}
    totals['raw_peaks'] = sum(img['raw_peaks'] for img in images.values())
    return {'settings': sg_v4.asdict(settings), 'scan_log': log, 'images': images, 'totals': totals}


def main(out, fiji=None):
    configs = {
        'local_multiscale_p3_t45': sg_v4.Settings(prominence=3, threshold=45),
        'legacy_python_p30_t45': sg_v4.Settings(prominence=30, threshold=45, engine='Legacy Python'),
    }
    if fiji:
        # Reference engine. The Fiji path is not part of the stored result.
        configs['fiji_native_p30_t45'] = sg_v4.Settings(prominence=30, threshold=45, engine='Fiji native', fiji_dir=fiji)
    versions = {m: importlib.import_module(m).__version__ for m in ('numpy', 'scipy', 'skimage', 'tifffile', 'PIL', 'xlsxwriter', 'matplotlib')}
    runs = {k: run(s) for k, s in configs.items()}
    for r in runs.values():
        r['settings'].pop('fiji_dir', None)
    if fiji:
        import sg_detection as det
        jar = det.find_fiji(fiji)[1]
        versions['ImageJ jar'] = Path(jar).name
        versions['ImageJ jar SHA256'] = hashlib.sha256(Path(jar).read_bytes()).hexdigest()
    result = {'description': 'Tomadi V7 baseline on EXAMPLE (commit 83c348e).' + ('' if fiji else ' Fiji native not covered.'),
              'python': platform.python_version(), 'platform': platform.platform(), 'versions': versions,
              'runs': runs}
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text(json.dumps(result, indent=1, sort_keys=True, default=float), encoding='utf-8')
    for k, r in result['runs'].items():
        print(k, json.dumps(r['totals']))


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('out', nargs='?', default=ROOT / 'baseline' / 'v7_example_baseline.json')
    ap.add_argument('--fiji', help='Fiji.app folder, to include the native reference engine')
    args = ap.parse_args()
    main(args.out, args.fiji)
