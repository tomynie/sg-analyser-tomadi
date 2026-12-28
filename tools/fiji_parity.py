"""Check that Tomadi's native engine returns exactly the coordinates of Fiji's
own Process > Find Maxima... > List command.

Usage (from the project folder):
    .venv\\Scripts\\python.exe tools\\fiji_parity.py C:\\path\\to\\Fiji [image_folder]

For every image pair (default: EXAMPLE), the exact 8-bit signal analysed by
Tomadi is written to a temporary TIFF. Fiji runs headless on those files with
the menu command, for prominences 10/30/50 x strict on/off x exclude edges
on/off, and saves each Results table. Each table is compared, as a set of
(x, y) pixels, with the native bridge output. Exit code 0 = all identical.
"""
from pathlib import Path
import sys, os, csv, subprocess, tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import tifffile as tif  # noqa: E402
import sg_v4, sg_detection as det  # noqa: E402

PROMS = (10, 30, 50)


def launcher(fiji):
    for name in ('fiji-windows-x64.exe', 'ImageJ-win64.exe', 'fiji-linux-x64', 'ImageJ-linux64'):
        if (Path(fiji) / name).exists():
            return str(Path(fiji) / name)
    raise SystemExit('No Fiji launcher found in ' + str(fiji))


def main(fiji, folder):
    exe, jar = det.find_fiji(fiji)
    pairs, _ = sg_v4.scan(folder)
    s = sg_v4.Settings()
    with tempfile.TemporaryDirectory(prefix='tomadi_parity_') as tmp:
        tmp = Path(tmp); lines = ['setBatchMode(true);']; signals = []
        for i, p in enumerate(pairs):
            a = sg_v4.load(p, s)[0]; signals.append((p.key, a))
            fn = (tmp / f'img{i}.tif').as_posix(); tif.imwrite(fn, a, imagej=True, metadata={'unit': 'pixel'})
            for prom in PROMS:
                for strict in (False, True):
                    for edge in (False, True):
                        opts = f'prominence={prom}' + (' strict' if strict else '') + (' exclude' if edge else '')
                        lines += [f'open("{fn}");', f'run("Find Maxima...", "{opts} output=List");',
                                  f'saveAs("Results", "{(tmp / f"r_{i}_{prom}_{strict}_{edge}.csv").as_posix()}");',
                                  'close("*");', 'run("Clear Results");']
        lines += ['eval("script","System.exit(0);");']
        (tmp / 'parity.ijm').write_text('\n'.join(lines), encoding='utf-8')
        subprocess.run([launcher(fiji), '--headless', '--console', '-macro', str(tmp / 'parity.ijm')],
                       cwd=fiji, capture_output=True, text=True, timeout=1800)
        ok = bad = 0
        for i, (key, a) in enumerate(signals):
            for prom in PROMS:
                for strict in (False, True):
                    for edge in (False, True):
                        f = tmp / f'r_{i}_{prom}_{strict}_{edge}.csv'
                        if not f.exists():
                            print('MISSING Fiji output', key, prom, strict, edge); bad += 1; continue
                        with f.open(newline='') as h:
                            ref = {(int(float(r['Y'])), int(float(r['X']))) for r in csv.DictReader(h)}
                        nat = set(det.native_cached(a.tobytes(), a.shape, prom, strict, edge, exe, jar, os.path.getmtime(jar)))
                        if ref == nat:
                            ok += 1
                        else:
                            bad += 1
                            print('DIFF', key, prom, strict, edge, 'only Fiji', len(ref - nat), 'only Tomadi', len(nat - ref))
        print(f'{Path(jar).name}: {ok}/{ok + bad} identical coordinate sets')
        return 0 if bad == 0 else 1


if __name__ == '__main__':
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    sys.exit(main(sys.argv[1], Path(sys.argv[2]) if len(sys.argv) > 2 else ROOT / 'EXAMPLE'))
